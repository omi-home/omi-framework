"""run's finish: the idle step keeps the groups of a plan-level review and of a release."""
import unittest

from fake_squad import PipelineBase
from omi_squad.pipeline.use_cases.run import finish, run


class FinishKeepsPlanGroups(PipelineBase):
    def test_finish_keeps_review_plan_group(self):
        # Catches: a finishing run stopping the review-plan container of a plan-level item while its review runs.
        # The fixture's feature item is OMI-1 (the packet names OMI-3; the fixture has no OMI-3 feature).
        reviewer = f"omi-1-ws-reviewer-{self.sq.label}"
        self.fake.docker.running.add(reviewer)
        self.fake.docker.labels[reviewer] = {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("OMI-1", self.fake.stop_keeps[-1])
        self.assertNotIn("OMI-2", self.fake.stop_keeps[-1])
        self.assertIn(reviewer, self.fake.docker.running)

    def test_finish_ignores_a_plan_level_item_at_an_active_stage(self):
        # Catches: a change (plan-level, not a task) at an active stage counted as a running task, so finish
        # never syncs the repos or stops the containers.
        key = self.board.call("add", "change", "Reshape", "--repo", "sandbox/api")["key"]
        self.board.move_stage(key, "gate")
        finish(self.ports(), self.sq, [])
        self.assertEqual(len(self.fake.stop_alls), 1)
        self.assertIn(key, self.fake.stop_keeps[-1])

    def test_finish_keeps_release_group(self):
        # Catches: a finishing run stopping the release container while a release is still running.
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("release", self.fake.stop_keeps[-1])


if __name__ == "__main__":
    unittest.main()
