"""Winux Pro bottle storage, runner management and process execution."""

from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import fcntl
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory, NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import yaml

from . import runner_archive

CATALOG = "https://raw.githubusercontent.com/bottlesdevs/components/main/"
REDUX = "nutty-redux-pro-1.0"
REDUX_BASE = "soda-11.0-5"
REDUX_ASSET = {
    "url": f"https://github.com/bottlesdevs/wine/releases/download/{REDUX_BASE}/{REDUX_BASE}-x86_64.tar.xz",
    "sha256": "63dfa05aee8be3a95bab4875a5dd69f432670ecb828491453bfc5e238e6f1595",
    "file_size": 154580296,
}
LOCAL_RUNNER = "local-wine-runner"
RUNNERS = {"nuttyredux": "Nutty Redux Pro 1.0", "soda": "Soda", "system": "System Wine",
           "local": "Imported Wine build"}
PROFILES = {"balanced": "Balanced", "performance": "Performance", "diagnostic": "Diagnostics"}
DEPENDENCIES = {"corefonts": "Microsoft core fonts", "vcrun2022": "Visual C++ 2015–2022",
                "dxvk": "DXVK (Direct3D 8–11)", "vkd3d": "VKD3D (Direct3D 12)"}


def xdg(variable, default):
    value = Path(os.environ.get(variable) or Path.home() / default)
    return value if value.is_absolute() else Path.home() / default


ROOT = xdg("XDG_DATA_HOME", ".local/share") / "winux-pro"
STATE = xdg("XDG_STATE_HOME", ".local/state") / "winux-pro"
BOTTLES = ROOT / "bottles"
MANAGED = ROOT / "runners"
SNAPSHOTS = ROOT / "snapshots"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
        staging = Path(temp.name)
        try:
            json.dump(value, temp, indent=2)
            temp.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


@contextmanager
def lock(name):
    folder = STATE / "locks"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Winux Pro is already working on this bottle or runner.") from error
        yield


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def folder_id(value):
    if not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Invalid bottle or snapshot ID.")
    return value


def bottle_path(bottle):
    return BOTTLES / folder_id(bottle["id"])


def list_bottles():
    bottles = [read_json(p) for p in BOTTLES.glob("*/bottle.json") if not p.parent.name.startswith(".")]
    return sorted(bottles, key=lambda bottle: bottle["name"].casefold())


def fetch(url, destination=None):
    request = Request(url, headers={"User-Agent": "Winux-Pro/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=45) as response:
                if destination is None:
                    return response.read(2_000_000)
                with destination.open("wb") as out:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
                return
        except HTTPError as error:
            if error.code != 429 and not 500 <= error.code < 600:
                raise RuntimeError(f"Couldn’t fetch Soda data from {urlsplit(url).hostname} (HTTP {error.code}).") from error
            failure = error
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as error:
            failure = error
        if attempt < 2:
            sleep(attempt + 1)
    raise RuntimeError(f"Couldn’t reach {urlsplit(url).hostname} after three attempts. {failure}") from failure


def latest_soda():
    arch = platform.machine()
    if arch not in ("x86_64", "aarch64"):
        raise RuntimeError("Soda catalog builds support x86_64 and aarch64 Linux.")
    catalog = yaml.safe_load(fetch(CATALOG + "input_files/3-soda.yml"))
    versions = {
        name: entry for name, entry in catalog.items()
        if re.fullmatch(r"soda-\d+(?:\.\d+)*-\d+", name)
        and entry.get("Channel") == "stable"
        and "linux" in entry.get("Platforms", [])
        and arch in entry.get("Architectures", [])
    }
    if not versions:
        raise RuntimeError("No stable Soda build is listed for this architecture.")
    name = max(versions, key=lambda version: int(versions[version]["Date"]))
    manifest = yaml.safe_load(fetch(CATALOG + f"runners/wine/{name}.yml"))
    expected = f"https://github.com/bottlesdevs/wine/releases/download/{name}/{name}-{arch}.tar.xz"
    asset = next((item for item in manifest["File"] if item.get("url") == expected), None)
    if not asset:
        raise RuntimeError(f"Unsupported Soda archive for {name}.")
    return name, asset


def valid_runner(path):
    return all(os.access(path / "bin" / command, os.X_OK) and
               (path / "bin" / command).is_file() for command in ("wine", "wineserver"))


def install_soda():
    with lock("soda"):
        name, asset = latest_soda()
        return install_runner(name, asset)


def download_soda(asset, archive):
    require_runner_space(archive.parent, int(asset["file_size"]))
    filename = Path(urlsplit(asset["url"]).path).name
    home = Path.home()
    caches = (xdg("XDG_DATA_HOME", ".local/share") / "bottles/temp",
              home / ".var/app/com.usebottles.bottles/data/bottles/temp")
    for cache in caches:
        candidate = cache / filename
        if not candidate.is_file():
            continue
        try:
            if candidate.stat().st_size == int(asset["file_size"]):
                shutil.copyfile(candidate, archive)
                if archive_matches(asset, archive):
                    return
        except FileNotFoundError:
            continue
        archive.unlink(missing_ok=True)
    fetch(asset["url"], archive)
    if not archive_matches(asset, archive):
        raise RuntimeError("The Soda archive failed the Bottles catalog integrity check. Try the download again.")


def archive_matches(asset, archive):
    if archive.stat().st_size != int(asset["file_size"]):
        return False
    with archive.open("rb") as stream:
        if "sha256" in asset:
            expected = asset["sha256"]
            digest = hashlib.file_digest(stream, "sha256")
        else:
            expected = asset["file_checksum"]
            digest = hashlib.file_digest(stream, lambda: hashlib.md5(usedforsecurity=False))
    return digest.hexdigest() == str(expected).lower()


def require_runner_space(folder, needed):
    free = shutil.disk_usage(folder).free
    if free < needed:
        mib = 1024 ** 2
        raise RuntimeError(f"Not enough free space in {folder}. Need {(needed + mib - 1) // mib} MiB "
                           f"and have {free // mib} MiB available.")


@contextmanager
def runner_install_errors(destination):
    try:
        yield
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise RuntimeError(f"The drive filled up while installing the runner in {destination}. "
                               "Free some disk space and retry.") from error
        raise
    except (tarfile.TarError, EOFError) as error:
        raise RuntimeError("Couldn’t unpack the Soda archive. Try the download again.") from error


def require_redux_arch():
    if platform.machine() != "x86_64":
        raise RuntimeError("Nutty Redux Pro 1.0 is available for x86_64 Linux.")


def install_nuttyredux():
    require_redux_arch()
    with lock("nuttyredux"):
        install_runner(REDUX, REDUX_ASSET)
    return f"Nutty Redux Pro 1.0 · {REDUX_BASE} installed"


def install_runner(name, asset):
    target = MANAGED / name
    if valid_runner(target):
        return name
    if target.exists():
        raise RuntimeError(f"Move the incomplete runner directory out of {target} and retry.")
    MANAGED.mkdir(parents=True, exist_ok=True)
    with runner_install_errors(MANAGED), TemporaryDirectory(prefix=".runner-", dir=MANAGED) as staging:
        work = Path(staging)
        archive = work / "runner.tar.xz"
        download_soda(asset, archive)
        tree = work / "extract"
        require_runner_space(work, runner_archive.payload_size(archive))
        tree.mkdir()
        runner_archive.extract(archive, tree)
        roots = [path for path in tree.iterdir() if path.is_dir() and not path.is_symlink()]
        root = next((path for path in [tree, *roots] if valid_runner(path)), None)
        if root is None:
            raise RuntimeError("The Soda archive does not contain bin/wine and bin/wineserver.")
        root.rename(target)
    return name


def import_runner(source):
    source = Path(source).resolve(strict=True)
    if not valid_runner(source):
        raise ValueError("Select a compatible runner folder containing bin/wine and bin/wineserver.")
    MANAGED.mkdir(parents=True, exist_ok=True)
    if MANAGED.resolve().is_relative_to(source):
        raise ValueError("Choose a separate unpacked runner folder.")
    target = MANAGED / LOCAL_RUNNER
    with lock("local-runner"):
        if target.exists():
            raise RuntimeError(f"A local Wine build is already registered at {target}.")
        with TemporaryDirectory(prefix=".import-", dir=MANAGED) as staging:
            copied = Path(staging) / "runner"
            shutil.copytree(source, copied, symlinks=True)
            if any(not (copied / "bin" / name).resolve().is_relative_to(copied.resolve())
                   for name in ("wine", "wineserver")) or not valid_runner(copied):
                raise RuntimeError("Runner executables must resolve inside the imported folder.")
            copied.rename(target)
    return "Local Wine build registered"


def soda_installed():
    return sorted(
        (entry.name for entry in MANAGED.glob("soda-*")
         if re.fullmatch(r"soda-\d+(?:\.\d+)*-\d+", entry.name) and valid_runner(entry)),
        key=lambda name: tuple(map(int, re.findall(r"\d+", name))),
        reverse=True,
    )


def runner_choice(family):
    if family == "soda":
        versions = soda_installed()
        if not versions:
            raise RuntimeError("Install Soda from Runners first.")
        return versions[0]
    if family == "nuttyredux":
        return REDUX
    if family == "local":
        return LOCAL_RUNNER
    return "system"


def runner_family(version):
    if version.startswith("soda-"):
        return "soda"
    return {REDUX: "nuttyredux", LOCAL_RUNNER: "local"}.get(version, "system")


def runner_status():
    soda = soda_installed()
    return {
        "soda": soda[0] if soda else "Download the latest stable release",
        "nuttyredux": "Installed" if valid_runner(MANAGED / REDUX) else f"{REDUX_BASE} · x86_64",
        "local": "Installed" if valid_runner(MANAGED / LOCAL_RUNNER) else "Register an unpacked Wine build.",
        "system": shutil.which("wine") or "Install Wine with your package manager",
    }


def runner_binary(version, binary):
    if version == "system":
        path = shutil.which(binary)
        if path:
            return path
    elif version in {REDUX, LOCAL_RUNNER} or re.fullmatch(r"soda-\d+(?:\.\d+)*-\d+", version):
        path = MANAGED / version / "bin" / binary
        if os.access(path, os.X_OK) and path.is_file():
            return str(path)
    raise RuntimeError(f"{binary} is unavailable for {version}. Open Runners to set it up.")


def wine_host_issue(output):
    versions = re.findall(r"GLIBC_(\d+(?:\.\d+)+)['`].*not found", output)
    if not versions:
        return None
    lowest = max(versions, key=lambda version: tuple(map(int, version.split("."))))
    return (f"This Soda build requires glibc {lowest} or newer. "
            "On this system you can use System Wine in the classic Library.")


def runner_launch_issue(version):
    binary = runner_binary(version, "wine")
    try:
        result = subprocess.run([binary, "--version"], capture_output=True, text=True,
                                errors="replace", timeout=15, check=False)
    except subprocess.TimeoutExpired:
        return "Wine did not respond to its version check."
    if result.returncode:
        output = (result.stderr or result.stdout).strip()
        return wine_host_issue(output) or output[-1500:] or f"Wine exited with code {result.returncode}."
    return None


def command_env(bottle, prefix, profile=True):
    env = os.environ.copy()
    env["WINEPREFIX"] = str(prefix)
    env.pop("WINEARCH", None)
    if bottle["runner"] == REDUX:
        env.setdefault("WINEDEBUG", "-all")
    server = runner_binary(bottle["runner"], "wineserver")
    env.update(WINE=runner_binary(bottle["runner"], "wine"), WINESERVER=server)
    env["PATH"] = f"{Path(server).parent}{os.pathsep}{env.get('PATH', os.defpath)}"
    if profile:
        if bottle["profile"] == "performance":
            env["WINEDEBUG"] = "-all"
        elif bottle["profile"] == "diagnostic":
            env["WINEDEBUG"] = "+timestamp,+pid,+seh"
    return env


def check_prefix(prefix):
    if not (prefix / "system.reg").is_file() or not (prefix / "drive_c").is_dir():
        raise ValueError("Select an existing Wine prefix folder containing system.reg and drive_c.")


def new_bottle(name, family, profile, source=None, snapshot=None):
    name = name.strip()
    if not name or len(name) > 80:
        raise ValueError("Enter a bottle name of 1–80 characters.")
    if family not in RUNNERS or profile not in PROFILES:
        raise ValueError("Choose a runner and a launch profile.")
    version = snapshot["runner"] if snapshot else runner_choice(family)
    bottle = {"id": uuid4().hex, "name": name, "runner": version,
              "profile": profile, "programs": list(snapshot["programs"]) if snapshot else []}
    BOTTLES.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bottle-", dir=BOTTLES) as temporary:
        staging = Path(temporary) / "bottle"
        staging.mkdir()
        prefix = staging / "prefix"
        if source is None:
            env = command_env(bottle, prefix, profile=False)
            log = staging / "launch.log"
            try:
                with log.open("wb") as logs:
                    subprocess.run([env["WINE"], "wineboot", "-i"], env=env, stdout=logs,
                                   stderr=subprocess.STDOUT, check=True)
                    subprocess.run([env["WINESERVER"], "-w"], env=env, check=True)
            except subprocess.CalledProcessError as error:
                with log.open("rb") as logs:
                    detail = logs.read(4096).decode(errors="replace").strip()
                raise RuntimeError(wine_host_issue(detail) or detail or str(error)) from error
            check_prefix(prefix)
        else:
            source = Path(source).resolve(strict=True)
            check_prefix(source)
            if (source in BOTTLES.resolve().parents or source == BOTTLES.resolve()
                    or staging.resolve().is_relative_to(source)):
                raise ValueError("Choose an individual Wine prefix.")
            shutil.copytree(source, prefix, symlinks=True)
        write_json(staging / "bottle.json", bottle)
        staging.rename(bottle_path(bottle))
    return bottle


def save_settings(bottle, family, profile, upgrade):
    with lock(bottle["id"]):
        path = bottle_path(bottle)
        bottle = read_json(path / "bottle.json")
        if family is not None and (runner_family(bottle["runner"]) != family or upgrade):
            ensure_idle(bottle)
            version = runner_choice(family)
            runner_binary(version, "wine")
            runner_binary(version, "wineserver")
            bottle["runner"] = version
        bottle["profile"] = profile
        write_json(path / "bottle.json", bottle)
    return "Bottle settings saved"


def exe_path(bottle, selection):
    path = Path(selection)
    return path if path.is_absolute() else bottle_path(bottle) / "prefix" / path


def change_program(bottle, selection, remove=False):
    with lock(bottle["id"]):
        home = bottle_path(bottle)
        bottle = read_json(home / "bottle.json")
        programs = bottle["programs"]
        if remove:
            programs.remove(selection)
        else:
            path = Path(selection).absolute()
            if not path.is_file() or path.suffix.casefold() not in (".exe", ".msi"):
                raise ValueError("Select an existing Windows .exe or .msi.")
            prefix = home / "prefix"
            entry = str(path.relative_to(prefix) if path.is_relative_to(prefix) else path)
            if entry not in programs:
                programs.append(entry)
        write_json(home / "bottle.json", bottle)
    return "Library updated"


def run_bottle(bottle, action, value=None):
    with lock(bottle["id"]):
        home = bottle_path(bottle)
        bottle = read_json(home / "bottle.json")
        env = command_env(bottle, home / "prefix")
        cwd = home / "prefix"
        if action == "program":
            path = exe_path(bottle, value)
            if not path.is_file() or path.suffix.casefold() not in (".exe", ".msi"):
                raise ValueError("Select an existing Windows .exe or .msi.")
            args = [env["WINE"], str(path)]
            if path.suffix.casefold() == ".msi":
                args = [env["WINE"], "msiexec", "/i", str(path)]
            gamemode = shutil.which("gamemoderun")
            if gamemode and bottle["profile"] == "performance":
                args.insert(0, gamemode)
            cwd = path.parent
        elif action == "dependency":
            command = shutil.which("winetricks")
            if value not in DEPENDENCIES or not command:
                raise RuntimeError("Install Winetricks with your package manager to add dependencies.")
            ensure_idle(bottle)
            args = [command, value]
        else:
            args = {"configure": [env["WINE"], "winecfg"],
                    "uninstall": [env["WINE"], "uninstaller"]}[action]
        log = home / "launch.log"
        if log.exists() and log.stat().st_size > 8 * 1024 * 1024:
            log.replace(home / "launch.previous.log")
        with log.open("ab") as output:
            output.write(f"\n[{datetime.now(timezone.utc).isoformat()}] {action} {value or ''}\n".encode())
            output.flush()
            result = subprocess.run(args, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"{action.capitalize()} exited with code {result.returncode}. Open the launch log for details.")
    return "Command completed"


def stop_session(bottle):
    home = bottle_path(bottle)
    bottle = read_json(home / "bottle.json")
    env = command_env(bottle, home / "prefix", profile=False)
    subprocess.run([env["WINESERVER"], "-k"], cwd=home / "prefix", env=env, check=True)
    return "Stop requested"


def ensure_idle(bottle):
    home = bottle_path(bottle)
    env = command_env(bottle, home / "prefix", profile=False)
    try:
        subprocess.run([env["WINESERVER"], "-w"], env=env, timeout=8, check=True)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Close the bottle’s Windows processes and retry.") from error


def snapshot_create(bottle):
    with lock(bottle["id"]):
        home = bottle_path(bottle)
        bottle = read_json(home / "bottle.json")
        ensure_idle(bottle)
        group = SNAPSHOTS / bottle["id"]
        group.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".snapshot-", dir=group) as temporary:
            staging = Path(temporary) / "snapshot"
            moment = datetime.now(timezone.utc).isoformat(timespec="seconds")
            shutil.copytree(home, staging, symlinks=True,
                            ignore=shutil.ignore_patterns("launch.log", "launch.previous.log"))
            write_json(staging / "snapshot.json", {"created": moment})
            staging.rename(group / uuid4().hex)
    return "Snapshot saved"


def snapshots(bottle):
    group = SNAPSHOTS / folder_id(bottle["id"])
    copies = [(path, read_json(path / "snapshot.json")["created"])
              for path in group.iterdir() if re.fullmatch(r"[0-9a-f]{32}", path.name)] if group.exists() else []
    return sorted(copies, key=lambda copy: copy[1], reverse=True)


def snapshot_restore(bottle, snapshot_id):
    folder = SNAPSHOTS / folder_id(bottle["id"]) / folder_id(snapshot_id)
    saved = read_json(folder / "bottle.json")
    return new_bottle(saved["name"][:65] + " (restored)", runner_family(saved["runner"]),
                      saved["profile"], folder / "prefix", snapshot=saved)


def archive_bottle(bottle):
    with lock(bottle["id"]):
        home = bottle_path(bottle)
        ensure_idle(read_json(home / "bottle.json"))
        archive = ROOT / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        home.rename(archive / home.name)
    return "Bottle moved to the Winux Pro archive"


def optimize_bottle(bottle):
    if not shutil.which("gamemoderun"):
        label = "Wine logging reduced. Install GameMode for per-session tuning."
    else:
        label = "Performance profile enabled. GameMode will wrap Windows program launches."
    save_settings(bottle, None, "performance", False)
    return label


def recharge():
    status = STATE / "recharge.json"
    with lock("recharge"):
        checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            latest, _ = latest_soda()
        except Exception as error:
            last = read_json(status) if status.exists() else {}
            write_json(status, {**last, "checked": checked, "error": str(error)})
            raise
        installed = soda_installed()
        write_json(status, {"checked": checked, "latest": latest})
    if latest in installed:
        return f"{latest} is installed"
    return f"{latest} is available from Runners"
