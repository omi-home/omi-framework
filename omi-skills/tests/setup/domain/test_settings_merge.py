"""settings_merge: add a skills section without dropping another module's settings."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.domain.settings_merge import _with_skills  # noqa: E402


class SettingsMerge(unittest.TestCase):
    def test_with_skills_keeps_other_sections(self):
        # Catches: setup dropping squad's section or overwriting the file's version.
        self.assertEqual(_with_skills(Path("/w"), {"apps": []}, {"version": 1, "squad": {"maxParallel": 3}}),
                         {"version": 1, "squad": {"maxParallel": 3}, "skills": {"apps": []}})

    def test_with_skills_refuses_existing_skills(self):
        # Catches: an existing skills section replaced by a fresh one.
        with self.assertRaisesRegex(ValueError, "already has a skills section"):
            _with_skills(Path("/w"), {"apps": []}, {"skills": {"apps": []}})


if __name__ == "__main__":
    unittest.main()
