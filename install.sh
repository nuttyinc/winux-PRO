#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
  -h|--help)
    cat <<'HELP'
Usage: bash install.sh
Installs Winux Pro for your Linux user. Run Winux Pro from your application menu.
Requires Python 3.11+, Python GI bindings, GTK 4.6+, and PyYAML.
A standalone download needs curl and tar. Wine, Winetricks, and GameMode
are optional system packages. See https://github.com/nuttyinc/winux-PRO.
HELP
    exit 0
    ;;
  '') ;;
  *) printf 'Unknown option: %s\n' "$1" >&2; exit 2 ;;
esac

if [[ $(uname -s) != Linux || $EUID -eq 0 ]]; then
  printf '%s\n' 'Run this installer on Linux as your regular desktop user.' >&2
  exit 1
fi

check_python() {
  "$1" - <<'PY'
import sys
import tarfile
assert sys.version_info >= (3, 11) and hasattr(tarfile, "data_filter")
import gi
import yaml
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
assert (Gtk.get_major_version(), Gtk.get_minor_version()) >= (4, 6)
PY
}
python=
for candidate in "${WINUX_PRO_PYTHON:-}" /usr/bin/python3 "$(command -v python3 || true)"; do
  if [[ -n $candidate && -x $candidate ]] && check_python "$candidate" 2>/dev/null; then
    python=$candidate
    break
  fi
done
if [[ -z $python ]]; then
  printf '%s\n' 'Install Python 3.11+ with current security updates, GTK 4.6+, PyGObject and PyYAML.' >&2
  printf '%s\n' 'Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-4.0 python3-yaml' >&2
  printf '%s\n' 'Fedora: sudo dnf install python3-gobject gtk4 python3-pyyaml' >&2
  exit 1
fi

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
if [[ ! -f $source_dir/winux_pro/__main__.py || ! -f $source_dir/LICENSE ]]; then
  command -v curl >/dev/null || { printf '%s\n' 'Install curl and run the installer again.' >&2; exit 1; }
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  curl --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
    https://codeload.github.com/nuttyinc/winux-PRO/tar.gz/refs/heads/main \
    --output "$stage/winux.tar.gz"
  "$python" - "$stage" <<'PY'
from pathlib import Path
import sys
import tarfile

stage = Path(sys.argv[1])
with tarfile.open(stage / "winux.tar.gz") as archive:
    archive.extractall(stage, filter="data")
PY
  unpacked=("$stage"/winux-PRO-*)
  [[ ${#unpacked[@]} -eq 1 && -d ${unpacked[0]} ]]
  stage_source=${unpacked[0]}
  source_dir=$stage_source
fi

"$python" - "$source_dir" <<'PY'
import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

source = Path(sys.argv[1])
home = Path.home()
data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
data = data if data.is_absolute() else home / ".local/share"
config = config if config.is_absolute() else home / ".config"
install = data / "winux-pro" / "app"
launcher = home / ".local/bin/winux-pro"


def atomic_write(path, value, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temp = Path(directory) / path.name
        temp.write_text(value, encoding="utf-8")
        temp.chmod(mode)
        temp.replace(path)


sources = {file.relative_to(source): file for file in sorted((source / "winux_pro").glob("*.py"))}
sources.update({Path("LICENSE"): source / "LICENSE", Path("winux.svg"): source / "site/winux.svg"})
engine = source / "engine"
if engine.is_dir():
    for name in ("bottles-next-cli", "bottles-winebridge.exe", "LICENSE", "upstream-revision"):
        relative = Path("engine") / name
        if not (source / relative).is_file():
            raise SystemExit(f"Incomplete engine bundle. Missing {relative}.")
        sources[relative] = source / relative
digest = hashlib.sha256()
for relative, file in sources.items():
    digest.update(str(relative).encode())
    digest.update(hashlib.sha256(file.read_bytes()).digest())
install.mkdir(parents=True, exist_ok=True)
version = install / digest.hexdigest()[:24]
if not version.exists():
    with TemporaryDirectory(dir=install) as directory:
        stage = Path(directory) / "release"
        stage.mkdir()
        for relative, file in sources.items():
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, destination)
        try:
            stage.rename(version)
        except OSError:
            if not version.is_dir():
                raise

atomic_write(launcher, "#!/bin/sh\n"
             f"cd -- {shlex.quote(str(version))} || exit 1\n"
             f"exec {shlex.quote(sys.executable)} -m winux_pro \"$@\"\n", 0o755)


def exec_quote(path, desktop=False):
    special = '\\"$' + chr(96) if desktop else '\\"'
    value = "".join("\\" + char if char in special else char for char in str(path))
    value = value.replace("%", "%%")
    if desktop:
        value = value.replace("\\", "\\\\")
    return '"' + value + '"'


icons = data / "icons/hicolor/scalable/apps"
atomic_write(icons / "com.nuttyinc.WinuxPro.svg", (version / "winux.svg").read_text(encoding="utf-8"))
atomic_write(data / "applications/com.nuttyinc.WinuxPro.desktop",
             "[Desktop Entry]\nType=Application\nName=Winux Pro\n"
             "Comment=Run Windows apps and games on Linux\n"
             f"Exec={exec_quote(launcher, desktop=True)}\n"
             "Icon=com.nuttyinc.WinuxPro\nTerminal=false\nCategories=Utility;\n")
units = config / "systemd/user"
atomic_write(units / "winux-pro-recharge.service",
             "[Unit]\nDescription=Winux Pro Recharge catalog check\n"
             "[Service]\nType=oneshot\n"
             f"ExecStart={exec_quote(launcher)} --recharge\n"
             "TimeoutStartSec=3min\n")
atomic_write(units / "winux-pro-recharge.timer",
             "[Unit]\nDescription=Daily Winux Pro Recharge catalog check\n"
             "[Timer]\nOnCalendar=daily\nRandomizedDelaySec=1h\nPersistent=true\n"
             "[Install]\nWantedBy=timers.target\n")
if shutil.which("systemctl"):
    subprocess.run(["systemctl", "--user", "daemon-reload"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=False)
print(f"Winux Pro installed. Open it from the application menu or run {shlex.quote(str(launcher))}.")
PY
