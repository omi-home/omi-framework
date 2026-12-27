"""resume_round (shared/domain/resume_round): the command that resumes a fix round from its message file."""
import unittest

import helpers  # noqa: F401  puts scripts/ on sys.path

from omi_squad.shared.domain.resume_round import resume_round


class ResumeRound(unittest.TestCase):
    def test_a_numbered_round_file_is_fixed_again(self):
        for name in ("fix-2.md", "gate-fail-10.md", "conflict-1.md"):
            with self.subTest(name=name):
                self.assertEqual(resume_round("OMI-2", name), f"omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/{name}")

    def test_any_other_file_or_none_goes_to_gate(self):
        for name in ("fix-nudge.md", "report.md", "fix-1.md.bak", "old-fix-1.md", None):
            with self.subTest(name=name):
                self.assertEqual(resume_round("OMI-2", name), "omi_squad.py gate OMI-2")


if __name__ == "__main__":
    unittest.main()
