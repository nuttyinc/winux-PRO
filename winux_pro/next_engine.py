"""Adapter for the pinned Bottles Next CLI and its WineBridge runtime."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import UUID

from . import core

REDUX_NAME = "Nutty Redux Pro"
REDUX_VERSION = "1.0.0"
BRIDGE_NAME = "Winux Pro WineBridge"
BRIDGE_VERSION = "0.1.0"


@dataclass(frozen=True)
class Prefix:
    id: str
    storage: str
    runner: str
    name: str


def engine_dir():
    return Path(__file__).resolve().parent.parent / "engine"


def executable():
    bundled = engine_dir() / "bottles-next-cli"
    return shutil.which(str(bundled)) or shutil.which("bottles-next-cli")


def bridge_binary():
    path = engine_dir() / "bottles-winebridge.exe"
    return path if path.is_file() else None


def _command(*args, timeout=90):
    cli = executable()
    if not cli:
        raise RuntimeError("Install the Winux Pro Linux bundle for the Bottles Next engine.")
    data = core.ROOT / "next"
    cache = core.xdg("XDG_CACHE_HOME", ".cache") / "winux-pro" / "next"
    config = core.xdg("XDG_CONFIG_HOME", ".config") / "winux-pro" / "next"
    runtime_home = os.environ.get("XDG_RUNTIME_DIR")
    runtime = Path(runtime_home) / "winux-pro" if runtime_home and Path(runtime_home).is_absolute() else data / "runtime"
    runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = dict(os.environ, XDG_DATA_HOME=str(data), XDG_CACHE_HOME=str(cache),
               XDG_CONFIG_HOME=str(config), XDG_RUNTIME_DIR=str(runtime))
    for name in ("WINEPREFIX", "WINEARCH", "WINE", "WINESERVER"):
        env.pop(name, None)
    env.setdefault("WINEDEBUG", "-all")
    # WineBridge can outlive the CLI and inherit these descriptors. Regular
    # files let us read the CLI result without waiting for the session to stop.
    with TemporaryFile() as output, TemporaryFile() as errors:
        try:
            result = subprocess.run([cli, *args], env=env, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=errors, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Bottles Next exceeded the time limit. Refresh the workspace and retry.") from error
        if result.returncode:
            detail = _read_capture(errors, limit=3000) or _read_capture(output, limit=3000)
            raise RuntimeError(detail.strip() or f"Bottles Next exited with code {result.returncode}.")
        return _read_capture(output)


def _read_capture(stream, limit=None):
    fd = stream.fileno()
    size = os.fstat(fd).st_size
    length = size if limit is None else min(size, limit)
    return os.pread(fd, length, size - length).decode(errors="replace")


def _names_path():
    return core.ROOT / "next-names.json"


def _names():
    path = _names_path()
    return core.read_json(path) if path.is_file() else {}


def list_prefixes():
    names = _names()
    prefixes = []
    for line in _command("prefix", "list").splitlines():
        prefix_id, storage, runner = line.split("\t")
        prefix_id = str(UUID(prefix_id))
        prefixes.append(Prefix(prefix_id, storage, runner, names.get(prefix_id, f"Bottle {prefix_id[:8]}")))
    return sorted(prefixes, key=lambda item: (item.name.casefold(), item.id))


def _local_addon(rows, name, version, role):
    for row in rows.splitlines():
        fields = row.split("\t")
        if len(fields) == 5 and fields[1:] == [name, version, role, "local"]:
            return str(UUID(fields[0]))
    return None


def _import(source, kind, name, version):
    result = _command("addons", "import", str(source), "--kind", kind, "--name", name,
                      "--version", version, timeout=300)
    addon_id = _local_addon(result, name, version, "runner" if kind == "wine" else kind)
    if addon_id is None:
        raise RuntimeError(f"Bottles Next did not return an ID for {name}.")
    return addon_id


def runtime_ids():
    core.require_redux_arch()
    rows = _command("addons", "list")
    runner_id = _local_addon(rows, REDUX_NAME, REDUX_VERSION, "runner")
    bridge_id = _local_addon(rows, BRIDGE_NAME, BRIDGE_VERSION, "winebridge")
    bridge = bridge_binary()
    if bridge_id is None and bridge is None:
        raise RuntimeError("The matching WineBridge binary is missing. Install the complete Linux bundle.")
    if runner_id and bridge_id:
        return runner_id, bridge_id
    with TemporaryDirectory(prefix="winux-pro-next-") as temporary:
        folder = Path(temporary)
        if runner_id is None:
            archive = folder / "soda.tar.xz"
            core.download_soda(core.REDUX_ASSET, archive)
            # Next treats the one top-level directory as the addon payload.
            tree = folder / "soda"
            tree.mkdir()
            with tarfile.open(archive) as source:
                source.extractall(tree, filter="data")
            roots = [path for path in tree.iterdir() if path.is_dir() and not path.is_symlink()]
            root = next((path for path in [tree, *roots] if core.valid_runner(path)), None)
            if root is None:
                raise RuntimeError("The pinned Soda archive does not contain a Wine runner.")
            with tarfile.open(archive, "w:xz", preset=1) as target:
                target.add(root, arcname="nutty-redux-pro")
            runner_id = _import(archive, "wine", REDUX_NAME, REDUX_VERSION)
        if bridge_id is None:
            archive = folder / "bridge.tar.gz"
            payload = folder / "winebridge"
            payload.mkdir()
            shutil.copy2(bridge, payload / "bottles-winebridge.exe")
            with tarfile.open(archive, "w:gz") as target:
                target.add(payload, arcname="winebridge")
            bridge_id = _import(archive, "winebridge", BRIDGE_NAME, BRIDGE_VERSION)
    return runner_id, bridge_id


def create(name):
    name = name.strip()
    if not name or len(name) > 80:
        raise ValueError("Enter a bottle name of 1–80 characters.")
    with core.lock("next-engine"):
        runner, bridge = runtime_ids()
        result = _command("prefix", "create", "--storage", "standard", "--arch", "win64",
                          "--runner", runner, "--winebridge", bridge, timeout=300)
        match = re.search(r"^id: ([0-9a-f-]+)$", result, re.MULTILINE)
        if not match:
            raise RuntimeError("Bottles Next did not return a prefix ID. Refresh the workspace.")
        prefix_id = str(UUID(match[1]))
        names = _names()
        names[prefix_id] = name
        core.write_json(_names_path(), names)
    return f"{name} created with Nutty Redux Pro 1.0"


def manage(prefix_id, *args, timeout=90):
    with core.lock("next-engine"):
        return _command("prefix", "manage", str(UUID(prefix_id)), *args, timeout=timeout)


def launch(prefix_id, filename):
    path = Path(filename).resolve(strict=True)
    suffix = path.suffix.casefold()
    if suffix not in {".exe", ".msi"} or not path.is_file():
        raise ValueError("Select an existing Windows .exe or .msi.")
    windows_path = "Z:" + str(path).replace("/", "\\")
    working_dir = "Z:" + str(path.parent).replace("/", "\\")
    program = windows_path if suffix == ".exe" else "C:\\windows\\system32\\msiexec.exe"
    args = () if suffix == ".exe" else ("--arg", "/i", "--arg", windows_path)
    manage(prefix_id, "launch", "--working-directory", working_dir, *args, "--", program, timeout=180)
    return f"Launched {path.name}"


def set_environment(prefix_id, key, value=None):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key) or key.upper() in {
        "WINEPREFIX", "WINE", "WINEARCH", "WINESERVER", "WINEBRIDGE_PORT_FILE"
    }:
        raise ValueError("Enter a valid custom environment variable name.")
    if value is None:
        manage(prefix_id, "env", "unset", "--", key)
    else:
        manage(prefix_id, "env", "set", "--", key, value)
    return f"Environment updated for {key}"


def remove(prefix_id):
    with core.lock("next-engine"):
        _command("prefix", "manage", str(UUID(prefix_id)), "delete")
        names = _names()
        names.pop(prefix_id, None)
        core.write_json(_names_path(), names)
    return "Bottle deleted"
