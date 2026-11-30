"""End-to-end checks for the real Wine and Bottles Next runtimes."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def classic():
    from winux_pro import core

    bottle = core.new_bottle("System Wine smoke test", "system", "balanced")
    prefix = core.bottle_path(bottle) / "prefix"
    core.check_prefix(prefix)
    env = core.command_env(bottle, prefix)
    result = subprocess.check_output([env["WINE"], "cmd.exe", "/c", "echo Winux Pro"], env=env)
    assert result.strip() == b"Winux Pro", result
    subprocess.run([env["WINESERVER"], "-w"], env=env, check=True)


def next_backend():
    from winux_pro import next_engine

    assert next_engine.list_prefixes() == []
    next_engine.create("Next smoke test")
    prefix, = next_engine.list_prefixes()
    assert (prefix.name, prefix.runner) == ("Next smoke test", "1.0.0"), prefix
    try:
        assert "arch:" in next_engine.manage(prefix.id, "show")
        next_engine.set_environment(prefix.id, "WINUX_SMOKE", "sample -value")
        assert "WINUX_SMOKE=sample -value" in next_engine.manage(prefix.id, "env", "list")
        next_engine.manage(prefix.id, "launch", "--arg", "/c", "--arg", "exit 0",
                           "--", r"C:\windows\system32\cmd.exe", timeout=180)
        next_engine.manage(prefix.id, "stop")
    finally:
        next_engine.remove(prefix.id)
    assert next_engine.list_prefixes() == []


def runners():
    from winux_pro import core

    soda = core.install_soda()
    subprocess.run([core.runner_binary(soda, "wine"), "--version"], check=True)
    core.install_nuttyredux()
    subprocess.run([core.runner_binary(core.REDUX, "wine"), "--version"], check=True)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with TemporaryDirectory() as temporary:
        for key, folder in (("DATA", "d"), ("STATE", "s"), ("CACHE", "c"), ("CONFIG", "f")):
            os.environ[f"XDG_{key}_HOME"] = str(Path(temporary) / folder)
        os.environ.pop("XDG_RUNTIME_DIR", None)
        {"classic": classic, "next": next_backend, "runners": runners}[sys.argv[1]]()
