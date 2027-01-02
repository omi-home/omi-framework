"""AppFiles adapter: present, read and write on a real folder."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.app_files import AppFiles  # noqa: E402


class AppFilesAdapter(unittest.TestCase):
    def test_write_read_exists(self):
        # Catches: a written file read back with CRLF or a BOM; present wrong before the write.
        with tempfile.TemporaryDirectory() as tmp:
            path, files = Path(tmp) / "x.txt", AppFiles()
            self.assertFalse(files.present(path))
            files.write(path, "a\nb\n")
            self.assertEqual((files.present(path), files.read(path)), (True, "a\nb\n"))
            self.assertEqual(path.read_bytes(), b"a\nb\n")

    def test_write_makes_the_parent_folder(self):
        # Catches: a script written into an app that has no `scripts/` yet.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "web/scripts/x.mjs"
            AppFiles().write(path, "a\n")
            self.assertEqual(path.read_bytes(), b"a\n")


if __name__ == "__main__":
    unittest.main()
