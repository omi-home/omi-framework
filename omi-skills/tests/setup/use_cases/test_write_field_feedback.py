"""write_field_feedback use case: the section, and the three refusals that leave the file alone."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.use_cases.write_field_feedback import write_field_feedback  # noqa: E402


class FakeSettings:
    def __init__(self, data=None, board=True):
        self.data = data if data is not None else {"version": 1, "skills": {"apps": []}}
        self.board = board
        self.saved = []

    def read(self, root):
        return self.data

    def save(self, root, data):
        self.saved.append(data)
        return root / "x"

    def exists(self, path):
        return self.board


class WriteFieldFeedback(unittest.TestCase):
    root = Path("/proj")
    framework = Path("/fw")

    def test_writes_the_three_keys_and_keeps_skills(self):
        # Catches: a write that drops the skills section or stores a relative workspace.
        s = FakeSettings()
        write_field_feedback(self.root, self.framework, False, ["acme"], s)
        self.assertEqual(s.saved, [{"version": 1, "skills": {"apps": []}, "field_feedback": {
            "workspace": "/fw", "project_label": False, "redact": ["acme"]}}])

    def test_refusals_leave_the_file_unchanged(self):
        # Catches: a second section, a workspace without a board, or the root as workspace being written.
        cases = [
            (FakeSettings({"field_feedback": {}}), self.framework),
            (FakeSettings(board=False), self.framework),
            (FakeSettings(), self.root),
        ]
        for s, ws in cases:
            with self.subTest(ws=ws, data=s.data):
                with self.assertRaises(ValueError):
                    write_field_feedback(self.root, ws, True, [], s)
                self.assertEqual(s.saved, [])


if __name__ == "__main__":
    unittest.main()
