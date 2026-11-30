from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from winux_pro import runner_archive


class RunnerArchiveTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.source = self.directory / "runner.tar.xz"
        self.payload = self.directory / "payload"
        self.payload.mkdir()

    def test_executable_and_internal_links_survive_extraction(self):
        executable = self.directory / "wine"
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o755)
        with tarfile.open(self.source, "w:xz") as archive:
            archive.add(executable, arcname="runner/bin/wine")
            alias = tarfile.TarInfo("runner/bin/wineboot")
            alias.type = tarfile.SYMTYPE
            alias.linkname = "wine"
            archive.addfile(alias)
        self.assertEqual(runner_archive.payload_size(self.source), executable.stat().st_size)
        runner_archive.extract(self.source, self.payload)
        path = self.payload / "runner/bin/wine"
        self.assertTrue(path.stat().st_mode & 0o100)
        self.assertEqual((path.parent / "wineboot").resolve(), path)

    def test_rejects_parent_paths_and_links_that_escape_the_payload(self):
        for name, link in (("../outside", None), ("runner/link", "../../outside")):
            with self.subTest(name=name):
                with tarfile.open(self.source, "w:xz") as archive:
                    entry = tarfile.TarInfo(name)
                    if link is None:
                        entry.type = tarfile.DIRTYPE
                    else:
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = link
                    archive.addfile(entry)
                with self.assertRaisesRegex(ValueError, "Unsafe"):
                    runner_archive.extract(self.source, self.payload)
                self.assertFalse((self.directory / "outside").exists())
