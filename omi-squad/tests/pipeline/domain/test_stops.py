"""Stops and the items that wait for main."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.stops import Stop, needs_main, stage_before_wait, waits_for_main


class Stops(unittest.TestCase):
    def test_only_merged_needs_no_main(self):
        self.assertFalse(needs_main(Stop("OMI-2", "merged", "abc")))
        self.assertTrue(needs_main(Stop("OMI-2", "findings", "runs/OMI-2/review.md")))

    def test_waits_for_main_when_blocked_or_waiting(self):
        # Catches: stop_all's guard (OMI-293) changing its condition, so a parked task's sessions are stopped.
        self.assertTrue(waits_for_main({"status": "blocked", "stage": "running"}))
        self.assertTrue(waits_for_main({"status": "in_progress", "stage": "waiting"}))
        self.assertFalse(waits_for_main({"status": "in_progress", "stage": "review"}))

    def test_uncollected_waits_for_main(self):
        # Catches: an uncollected new test file sent to the engineer as a fix round instead of main (OMI-360).
        self.assertIn("uncollected", __import__("omi_squad.pipeline.domain.stops", fromlist=["WAIT_FOR_MAIN"]).WAIT_FOR_MAIN)
        self.assertTrue(needs_main(Stop("OMI-2", "uncollected", "x.test.mjs")))

    def test_stage_before_wait(self):
        state = {"stage_before_wait": "review"}
        self.assertEqual(stage_before_wait({"stage": "waiting"}, state), "review")
        self.assertEqual(stage_before_wait({"stage": "gate"}, state), "gate")
        self.assertIsNone(stage_before_wait({"stage": "waiting"}, {}))


if __name__ == "__main__":
    unittest.main()
