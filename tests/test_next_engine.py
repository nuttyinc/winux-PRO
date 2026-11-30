from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
