"""write_skills use case: write the skills section and refuse a repo root or legacy config."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.use_cases.write_skills import repo_root_error, write_skills  # noqa: E402
from omi_skills.shared.domain.config import LEGACY_CONFIG, SETTINGS_PATH  # noqa: E402


class FakeSettings:
    def __init__(self, data=None, legacy=False):
        self.data = data if data is not None else {"version": 1, "squad": {"x": 1}}
        self.legacy = legacy
        self.saved = []

    def read(self, root):
        return self.data

    def save(self, root, data):
        self.saved.append((root, data))
        return root / SETTINGS_PATH

    def exists(self, path):
        return path.name == LEGACY_CONFIG and self.legacy


class FakeTree:
    def __init__(self, git=False):
        self.git = git

    def exists(self, path):
        return self.git


class WriteSkills(unittest.TestCase):
    def setUp(self):
        self.root = Path("/workspace")

    def test_write_skills_saves_settings_with_the_skills_section(self):
        # Catches: a write that drops another module's section or returns the wrong path.
        settings = FakeSettings()
        self.assertEqual(write_skills(self.root, {"apps": []}, settings), self.root / SETTINGS_PATH)
        self.assertEqual(settings.saved, [(self.root, {"version": 1, "squad": {"x": 1}, "skills": {"apps": []}})])

    def test_write_skills_refuses_legacy_config_and_repo_root(self):
        # Catches: writing a second config next to a legacy one; writing into a git repo root.
        settings = FakeSettings(legacy=True)
        with self.assertRaisesRegex(ValueError, ".omi-skills.json exists; run migrate first"):
            write_skills(self.root, {"apps": []}, settings)
        self.assertEqual(settings.saved, [])
        self.assertIsNone(repo_root_error(self.root, FakeTree()))
        self.assertIn("is a git repository root", repo_root_error(self.root, FakeTree(git=True)))


if __name__ == "__main__":
    unittest.main()
