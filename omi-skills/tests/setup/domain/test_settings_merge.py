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
            _with_skills(Path("/w"), {"apps": []}, {"skills": {"apps": [{"path": ".", "stack": "go"}]}})

    def test_with_skills_refuses_a_section_without_an_app_list(self):
        # Catches: a broken or hand-written section taken for an empty one and filled.
        for old in ({}, {"apps": None}, {"apps": {}}, None, []):
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, "already has a skills section"):
                _with_skills(Path("/w"), {"apps": []}, {"skills": old})

    def test_with_skills_fills_an_empty_section_and_keeps_its_keys(self):
        # Catches: hand-set mode, ignore or verify lost when the first app is filled in.
        old = {"apps": [], "mode": "warn", "ignore": ["x"], "architecture": True, "verify": ["make lint"]}
        app = {"path": ".", "stack": "go"}
        new = {"apps": [app], "verify": [], "mode": "block"}
        self.assertEqual(_with_skills(Path("/w"), new, {"version": 1, "squad": {"x": 1}, "skills": old}),
                         {"version": 1, "squad": {"x": 1}, "skills": {**old, "apps": [app]}})

    def test_with_skills_keeps_a_hand_set_verify_over_the_detected_one(self):
        # Catches: a hand-set command replaced by the detected one.
        app = {"path": ".", "stack": "go"}
        existing = {"skills": {"apps": [], "verify": ["make lint"]}}
        self.assertEqual(_with_skills(Path("/w"), {"apps": [app], "verify": ["make test"]}, existing)["skills"],
                         {"apps": [app], "verify": ["make lint"]})

    def test_with_skills_fills_an_empty_or_missing_verify_and_adds_none_when_neither_has_one(self):
        # Catches: detected verify commands dropped; an empty verify key invented.
        app = {"path": ".", "stack": "go"}
        existing = {"skills": {"apps": []}}
        self.assertEqual(_with_skills(Path("/w"), {"apps": [app], "verify": ["make test"]}, existing)["skills"],
                         {"apps": [app], "verify": ["make test"]})
        emptied = {"skills": {"apps": [], "verify": []}}
        self.assertEqual(_with_skills(Path("/w"), {"apps": [app], "verify": ["make test"]}, emptied)["skills"],
                         {"apps": [app], "verify": ["make test"]})
        self.assertEqual(_with_skills(Path("/w"), {"apps": [app]}, existing)["skills"], {"apps": [app]})


if __name__ == "__main__":
    unittest.main()
