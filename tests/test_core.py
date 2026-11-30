import hashlib
from pathlib import Path
from urllib.error import URLError
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from winux_pro import core


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        changes = patch.multiple(core, ROOT=root, STATE=root / "state", BOTTLES=root / "bottles",
                                 MANAGED=root / "runners", SNAPSHOTS=root / "snapshots")
        changes.start()
        self.addCleanup(changes.stop)
        self.source = root / "runner"
        self.source.mkdir()
        binary = self.source / "bin"
        binary.mkdir()
        scripts = {
            "wineserver": "#!/bin/sh\nexit 0\n",
            "wine": """#!/bin/sh
set -eu
if [ "$1" = wineboot ]; then
    mkdir -p "$WINEPREFIX/drive_c" "$WINEPREFIX/dosdevices"
    touch "$WINEPREFIX/system.reg"
    ln -s ../drive_c "$WINEPREFIX/dosdevices/c:"
else
    printf '%s\n' "$@"
fi
""",
        }
        for command, text in scripts.items():
            path = binary / command
            path.write_text(text)
            path.chmod(0o755)

    def test_library_and_snapshot_round_trip(self):
        core.import_runner(self.source)
        bottle = core.new_bottle("Game room", "local", "balanced")
        home = core.bottle_path(bottle)
        program = home / "prefix/drive_c/Setup.msi"
        program.touch()
        core.change_program(bottle, program)
        core.run_bottle(bottle, "program", str(program))
        self.assertIn("/i", (home / "launch.log").read_text())
        core.optimize_bottle(bottle)
        core.snapshot_create(bottle)
        snapshot, _ = core.snapshots(bottle)[0]
        restored = core.snapshot_restore(bottle, snapshot.name)
        self.assertEqual(restored["programs"], ["drive_c/Setup.msi"])
        self.assertEqual(restored["profile"], "performance")
        self.assertEqual(restored["runner"], core.LOCAL_RUNNER)
        self.assertTrue(core.exe_path(restored, restored["programs"][0]).is_file())
        self.assertTrue((core.bottle_path(restored) / "prefix/dosdevices/c:").is_symlink())
        core.archive_bottle(bottle)
        self.assertEqual(core.list_bottles(), [restored])

    def test_soda_integrity_before_publish(self):
        archive = self.source.parent / "soda.tar.xz"
        with tarfile.open(archive, "w:xz") as tar:
            tar.add(self.source, arcname="soda")
        asset = {"url": "https://example.invalid/build", "file_size": archive.stat().st_size,
                 "file_checksum": "0" * 32}
        with patch.object(core, "latest_soda", return_value=("soda-11.0-10", asset)), \
             patch.object(core, "fetch", side_effect=lambda _url, target: target.write_bytes(archive.read_bytes())):
            with self.assertRaisesRegex(RuntimeError, "integrity"):
                core.install_soda()
            self.assertEqual(core.soda_installed(), [])
            asset["file_checksum"] = hashlib.md5(archive.read_bytes(), usedforsecurity=False).hexdigest()
            self.assertEqual(core.install_soda(), "soda-11.0-10")
            self.assertEqual(core.soda_installed(), ["soda-11.0-10"])

    def test_recharge_records_a_failed_check(self):
        asset = ("soda-11.0-10", {})
        with patch.object(core, "latest_soda", return_value=asset):
            core.recharge()
        with patch.object(core, "latest_soda", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                core.recharge()
        status = core.read_json(core.STATE / "recharge.json")
        self.assertEqual(status["latest"], asset[0])
        self.assertEqual(status["error"], "offline")

    def test_pinned_sha256_and_local_import_install_distinct_runners(self):
        archive = self.source.parent / "pinned.tar.xz"
        with tarfile.open(archive, "w:xz") as tar:
            tar.add(self.source, arcname="runner")
        asset = {"url": "https://example.invalid/soda", "file_size": archive.stat().st_size,
                 "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
        core.import_runner(self.source)
        self.assertFalse(core.valid_runner(core.MANAGED / core.REDUX))
        with patch.object(core, "REDUX_ASSET", asset), \
             patch.object(core, "require_redux_arch"), \
             patch.object(core, "fetch", side_effect=lambda _url, target: target.write_bytes(archive.read_bytes())):
            core.install_nuttyredux()
        self.assertTrue(core.valid_runner(core.MANAGED / core.REDUX))
        self.assertEqual(core.runner_family(core.LOCAL_RUNNER), "local")

    def test_low_disk_space_leaves_no_partial_runner(self):
        asset = {"url": "https://example.invalid/soda", "file_size": 2048}
        with patch.object(core, "latest_soda", return_value=("soda-11.0-10", asset)), \
             patch.object(core.shutil, "disk_usage") as usage, patch.object(core, "fetch") as fetch:
            usage.return_value.free = 1024
            with self.assertRaisesRegex(RuntimeError, "Not enough free space"):
                core.install_soda()
        fetch.assert_not_called()
        self.assertEqual(list(core.MANAGED.iterdir()), [])

    def test_network_error_retries_then_reports_the_host(self):
        with patch.object(core, "urlopen", side_effect=URLError("connection closed")) as request, \
             patch.object(core, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "example.invalid after three attempts"):
                core.fetch("https://example.invalid/catalog")
        self.assertEqual(request.call_count, 3)

    def test_runner_reports_a_missing_glibc_version(self):
        output = "wine: libc.so.6: version `GLIBC_2.38' not found (required by ntdll.so)"
        with patch.object(core, "runner_binary", return_value="/runner/bin/wine"), \
             patch.object(core.subprocess, "run") as launch:
            launch.return_value.returncode = 1
            launch.return_value.stderr = output
            self.assertIn("glibc 2.38 or newer", core.runner_launch_issue("soda-11.0-10"))
