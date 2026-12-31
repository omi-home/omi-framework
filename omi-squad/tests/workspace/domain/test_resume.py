"""resume_command (workspace/domain/resume): the command that picks up an orphaned item."""
import unittest

import helpers  # noqa: F401  puts scripts/ on sys.path

from omi_squad.workspace.domain.resume import ORPHAN_STAGES, resume_command


class ResumeCommand(unittest.TestCase):
    def test_quality_control_chore_reruns_quality_control(self):
        # Catches: a quality control chore resumed with a gate or fix command.
        item = {"key": "OMI-9", "stage": "running", "labels": ["quality-control"], "repo": "sandbox/api"}
        self.assertEqual(resume_command(item, []), "omi_squad.py quality-control sandbox/api")

    def test_plan_review_chore_reruns_review_draft(self):
        item = {"key": "OMI-9", "stage": "review", "labels": ["plan-review"], "repo": "sandbox/api"}
        self.assertEqual(resume_command(item, []), "omi_squad.py review-draft <plan> --repo sandbox/api")

    def test_fixing_item_resumes_the_highest_numbered_fix_file(self):
        # Catches: fix-10.md losing to fix-2.md in a string sort.
        item = {"key": "OMI-2", "stage": "fixing", "labels": []}
        self.assertEqual(resume_command(item, ["fix-2.md", "fix-10.md"]),
                         "omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/fix-10.md")

    def test_any_other_item_reruns_the_gate(self):
        # Catches: a running item resumed as a fix, or a fixing item with no fix file left without a command.
        self.assertEqual(resume_command({"key": "OMI-2", "stage": "running"}, ["fix-1.md"]), "omi_squad.py gate OMI-2")
        self.assertEqual(resume_command({"key": "OMI-2", "stage": "fixing"}, []), "omi_squad.py gate OMI-2")

    def test_orphan_stages(self):
        self.assertEqual(ORPHAN_STAGES, ("running", "fixing", "gate", "review"))


if __name__ == "__main__":
    unittest.main()
