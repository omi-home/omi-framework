"""SettingsFile adapter: .omi/omi-setting.json read and save, and the legacy-file moves."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.omi_settings import SettingsFile  # noqa: E402


class SettingsFileAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.files = SettingsFile()

    def tearDown(self):
        self._tmp.cleanup()

    def test_save_then_read_round_trips(self):
        # Catches: a saved settings file that read does not give back, or a missing .omi folder.
        self.files.save(self.root, {"version": 1, "skills": {"apps": []}})
        self.assertEqual(self.files.read(self.root), {"version": 1, "skills": {"apps": []}})
        text = (self.root / ".omi" / "omi-setting.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), {"version": 1, "skills": {"apps": []}})
        self.assertTrue(text.endswith("\n"))

    def test_rmdir_removes_an_empty_folder(self):
        # Catches: an empty legacy folder left behind.
        (self.root / "old").mkdir()
        self.assertEqual(self.files.rmdir(self.root / "old"), "removed")
        self.assertFalse((self.root / "old").exists())

    def test_rmdir_keeps_a_folder_with_files(self):
        # Catches: a user's file deleted, or a folder that is kept reported as removed.
        (self.root / "old").mkdir()
        (self.root / "old" / "notes.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(self.files.rmdir(self.root / "old"), "kept")
        self.assertTrue((self.root / "old" / "notes.txt").is_file())

    def test_rmdir_of_a_missing_folder_is_absent(self):
        # Catches: a folder that never existed reported as kept.
        self.assertEqual(self.files.rmdir(self.root / "never"), "absent")


if __name__ == "__main__":
    unittest.main()
