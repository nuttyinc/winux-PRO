import os
from pathlib import Path
import shutil
import signal
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from winux_pro import core, next_engine


class NextEngineTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        overrides = patch.multiple(core, ROOT=self.root, STATE=self.root / "state")
        overrides.start()
        self.addCleanup(overrides.stop)

    def test_create_list_and_delete_keep_the_same_uuid(self):
        prefix_id = str(uuid4())
        runner, bridge = str(uuid4()), str(uuid4())
        with patch.object(next_engine, "runtime_ids", return_value=(runner, bridge)), \
             patch.object(next_engine, "_command", side_effect=[
                 f"id: {prefix_id}\nstorage: Standard\n",
                 f"{prefix_id}\tStandard\t1.0.0\n",
                 "",
             ]) as cli:
            next_engine.create(" Project files ")
            self.assertEqual(next_engine.list_prefixes(), [
                next_engine.Prefix(prefix_id, "Standard", "1.0.0", "Project files")
            ])
            next_engine.remove(prefix_id)
        self.assertEqual(cli.call_args_list[0].args, (
            "prefix", "create", "--storage", "standard", "--arch", "win64",
            "--runner", runner, "--winebridge", bridge,
        ))
        self.assertEqual(cli.call_args_list[-1].args, ("prefix", "manage", prefix_id, "delete"))
        self.assertEqual(core.read_json(self.root / "next-names.json"), {})

    def test_msi_path_and_arguments_stay_separate(self):
        installer = self.root / "Install file.MSI"
        installer.touch()
        prefix_id = str(uuid4())
        with patch.object(next_engine, "manage") as manage:
            next_engine.launch(prefix_id, installer)
        windows_path = "Z:" + str(installer).replace("/", "\\")
        self.assertEqual(manage.call_args.args[-4:], (
            "--arg", windows_path, "--", r"C:\windows\system32\msiexec.exe",
        ))

    def test_external_runner_and_bridge_rows_do_not_count_as_installed(self):
        installed = str(uuid4())
        rows = (
            f"{uuid4()}\tNutty Redux Pro\t1.0.0\trunner\tdownloadable\n"
            f"{installed}\tNutty Redux Pro\t1.0.0\trunner\tlocal\n"
        )
        self.assertEqual(next_engine._local_addon(rows, next_engine.REDUX_NAME, "1.0.0", "runner"),
                         installed)
        self.assertIsNone(next_engine._local_addon(rows, next_engine.REDUX_NAME, "1.0.0", "winebridge"))

    def test_next_addons_have_one_payload_directory(self):
        runner = self.root / "runner"
        binaries = runner / "bin"
        binaries.mkdir(parents=True)
        for name in ("wine", "wineserver"):
            binary = binaries / name
            binary.touch(mode=0o755)
        source = self.root / "soda.tar.xz"
        with tarfile.open(source, "w:xz") as archive:
            archive.add(runner, arcname="upstream")
        bridge = self.root / "WineBridge.exe"
        bridge.touch()
        expected = {
            "wine": {"upstream", "upstream/bin", "upstream/bin/wine", "upstream/bin/wineserver"},
            "winebridge": {"winebridge", "winebridge/bottles-winebridge.exe"},
        }

        def verify_archive(path, kind, _name, _version):
            if kind == "wine":
                self.assertEqual(path.read_bytes(), source.read_bytes())
            with tarfile.open(path) as archive:
                self.assertEqual(set(archive.getnames()), expected[kind])
            return kind

        with patch.object(next_engine, "bridge_binary", return_value=bridge), \
             patch.object(next_engine, "_command", return_value=""), \
             patch.object(next_engine, "_import", side_effect=verify_archive), \
             patch.object(core, "require_redux_arch"), \
             patch.object(core, "download_soda", side_effect=lambda _, dest: shutil.copyfile(source, dest)):
            self.assertEqual(next_engine.runtime_ids(), ("wine", "winebridge"))

    def test_command_returns_while_wine_child_keeps_output_open(self):
        cli = self.root / "mock-bottles-next"
        cli.write_text('#!/bin/sh\nsleep 5 &\nprintf "%s\\n" "$!"\n')
        cli.chmod(0o755)
        with patch.object(next_engine, "executable", return_value=str(cli)), \
             patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}):
            pid = int(next_engine._command("prefix", "list", timeout=1).strip())
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


if __name__ == "__main__":
    unittest.main()
