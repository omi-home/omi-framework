"""Stops and the items that wait for main."""
import unittest

import helpers  # noqa: F401
from omi_squad.shared.domain.errors import SquadError
from omi_squad.pipeline.domain.stops import Stop, WAIT_FOR_MAIN, infra_resume, locked_stop, needs_main, \
    stage_before_wait, start_after_quota, waits_for_main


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

    def test_locked_stop_names_paths_and_holders(self):
        # Catches: a lock conflict reported as a scope stop, with no holder to wait for.
        stop = locked_stop("OMI-9", "omi-board: locked: a/b.py (OMI-7), c.py (OMI-8)", rerun="gate OMI-9")
        self.assertEqual((stop.key, stop.kind), ("OMI-9", "locked"))
        self.assertEqual(stop.detail, "a/b.py (OMI-7), c.py (OMI-8); rerun `gate OMI-9` after OMI-7, OMI-8 merge")
        self.assertIn("locked", WAIT_FOR_MAIN)
        self.assertTrue(needs_main(stop))

    def test_locked_stop_one_holder(self):
        stop = locked_stop("OMI-9", "locked: a.py (OMI-7), b.py (OMI-7)", rerun="gate OMI-9")
        self.assertEqual(stop.detail, "a.py (OMI-7), b.py (OMI-7); rerun `gate OMI-9` after OMI-7 merge")

    def test_locked_stop_names_the_rerun_command(self):
        # Catches: the rerun clause always saying `gate`, which drops a fix message.
        fix = "fix OMI-9 .omi/squad/runs/OMI-9/fix-2.md"
        stop = locked_stop("OMI-9", "omi-board: locked: a.py (OMI-7)", rerun=fix)
        self.assertEqual(stop.detail, f"a.py (OMI-7); rerun `{fix}` after OMI-7 merge")
        stop = locked_stop("OMI-9", "omi-board: locked: a.py (OMI-7)", rerun="gate OMI-9")
        self.assertEqual(stop.detail, "a.py (OMI-7); rerun `gate OMI-9` after OMI-7 merge")

    def test_locked_stop_other_key_prefix(self):
        # Catches: holders matched only with the OMI prefix, so `board.idPrefix` workspaces get no wait-for target.
        stop = locked_stop("ACME-9", "locked: a.py (ACME-7)", rerun="gate ACME-9")
        self.assertEqual(stop.detail, "a.py (ACME-7); rerun `gate ACME-9` after ACME-7 merge")

    def test_locked_stop_without_holder_has_no_rerun_clause(self):
        self.assertEqual(locked_stop("OMI-9", "omi-board: locked: a.py", rerun="gate OMI-9").detail, "a.py")

    def test_locked_stop_raises_a_non_lock_error(self):
        # Catches: any board error reported as a lock conflict.
        with self.assertRaises(SquadError):
            locked_stop("OMI-9", "omi-board: no such item OMI-9", rerun="gate OMI-9")

    def test_infra_resume_running_runs_the_task(self):
        # Catches: main told to re-gate a task whose engineer never finished, dropping its findings path.
        self.assertEqual(infra_resume("OMI-2", "running", "fix-1.md"), "omi_squad.py run OMI-2")

    def test_infra_resume_fixing_resumes_the_round_file(self):
        # Catches: a parked fixing stop resending the numbered fix message of an old round, so the engineer
        # never sees its latest message (a gate failure or conflict mid-round) and stops the same way forever.
        for name in ("fix-2.md", "gate-fail-1.md", "conflict-3.md"):
            with self.subTest(round_file=name):
                self.assertEqual(infra_resume("OMI-2", "fixing", name),
                                 f"omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/{name}")

    def test_infra_resume_fixing_with_a_nudge_round_falls_back_to_gate(self):
        # Catches: `fix` resending a nudge that already went out, so the recovered work is never gated and
        # the engineer finishes the same round again; `gate` recovers the work and resumes the engineer.
        for name in ("report-nudge.md", "cutoff-resume.md", "proof-nudge.md", None):
            with self.subTest(round_file=name):
                self.assertEqual(infra_resume("OMI-2", "fixing", name), "omi_squad.py gate OMI-2")

    def test_infra_resume_falls_back_to_gate(self):
        # Catches: a task stopped before/at the gate told to run again instead of re-gating it.
        self.assertEqual(infra_resume("OMI-2", "gate", "fix-1.md"), "omi_squad.py gate OMI-2")
        self.assertEqual(infra_resume("OMI-2", None, None), "omi_squad.py gate OMI-2")
        self.assertEqual(infra_resume("OMI-2", "fixing", None), "omi_squad.py gate OMI-2")

    def test_stage_before_wait(self):
        state = {"stage_before_wait": "review"}
        self.assertEqual(stage_before_wait({"stage": "waiting"}, state), "review")
        self.assertEqual(stage_before_wait({"stage": "gate"}, state), "gate")
        self.assertIsNone(stage_before_wait({"stage": "waiting"}, {}))

    @staticmethod
    def _after_quota(stage, has_report, round_file=None, last_stop="quota"):
        state = {"last_stop": last_stop, "stage_before_wait": stage, "round_file": round_file}
        return start_after_quota(state, has_report)

    def test_after_quota_at_the_gate_or_review_with_a_report_gates(self):
        for stage in ("gate", "review"):
            for round_file in (None, "fix-1.md"):
                with self.subTest(stage=stage, round_file=round_file):
                    self.assertEqual(self._after_quota(stage, True, round_file), "gate")

    def test_after_quota_at_the_review_gates_whatever_the_report_says(self):
        # Catches: a quota stop at the review of a task whose report is not DONE (its engineer asked a
        # question) starting over, so a second engineer run throws the finished work away.
        for has_report in (True, False):
            for round_file in (None, "fix-1.md"):
                with self.subTest(has_report=has_report, round_file=round_file):
                    self.assertEqual(self._after_quota("review", has_report, round_file), "gate")

    def test_after_quota_at_the_gate_without_a_report_starts_over(self):
        for round_file in (None, "fix-1.md"):
            with self.subTest(round_file=round_file):
                self.assertIsNone(self._after_quota("gate", False, round_file))

    def test_after_quota_at_fixing_with_a_file_fixes(self):
        for has_report in (True, False):
            with self.subTest(has_report=has_report):
                self.assertEqual(self._after_quota("fixing", has_report, "fix-1.md"), "fix")

    def test_after_quota_at_fixing_without_a_file_gates_a_report(self):
        self.assertEqual(self._after_quota("fixing", True), "gate")
        self.assertIsNone(self._after_quota("fixing", False))

    def test_after_quota_before_any_work_starts_over(self):
        for stage in ("running", "ready", None):
            with self.subTest(stage=stage):
                self.assertIsNone(self._after_quota(stage, True, "fix-1.md"))
        self.assertIsNone(start_after_quota({"last_stop": "quota"}, True))

    def test_after_another_stop_starts_as_today(self):
        # Catches: a plain `run` after a stop main handled going on at an old stage.
        for last_stop in (None, "findings", "infra"):
            for stage in ("gate", "fixing"):
                with self.subTest(last_stop=last_stop, stage=stage):
                    self.assertIsNone(self._after_quota(stage, True, "fix-1.md", last_stop))
        self.assertIsNone(start_after_quota({}, True))


if __name__ == "__main__":
    unittest.main()
