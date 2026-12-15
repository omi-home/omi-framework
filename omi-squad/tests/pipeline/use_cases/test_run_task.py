"""run_task: the one free nudge for a missing report."""
import unittest

from fake_squad import PipelineBase
from omi_squad.pipeline.use_cases.run_task import run_task
from omi_squad.shared.adapters.run_state import RunState


class ReportNudge(PipelineBase):
    """An engineer run without a valid report gets one resume to write it, never counted."""

    def _sequence_agent(self, first, rest):
        """The first engineer call runs `first`; every later one runs `rest`."""
        calls = []

        def agent(slot, argv, cwd):
            calls.append(argv)
            return (first if len(calls) == 1 else rest)(slot, argv, cwd)
        return agent, calls

    def test_missing_report_nudged_once_then_merges(self):
        # Catches: an engineer ending without a valid report being stopped for main at once, instead of one free
        # nudge to write it; or the nudge counting as an attempt.
        agent, calls = self._sequence_agent(
            self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None),
            self.fake.agent_writes({"a.go": "package a // mine\n"}))
        self.fake.agent = agent
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "merged"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # the nudge is not an attempt
        self.assertEqual(len(self.fake.harness_argvs()), 2)                       # dispatch + one resume
        # The merge cleanup removes report-nudge.md (only report/review/summary/state stay); the resume's
        # argv names it and summary.md records the nudge.
        self.assertIn("/runs/OMI-2/report-nudge.md", " ".join(self.fake.harness_argvs()[1]))
        self.assertIn("report nudge", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_missing_report_twice_blocks_after_one_nudge(self):
        # Catches: a second missing report being nudged again (or counting), instead of the blocked stop for main.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None)
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-2", "blocked", "engineer wrote no valid report.md"))
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 2)   # exactly one resume (the nudge)
        self.assertTrue((self.fake.runs("OMI-2") / "report-nudge.md").exists())

    def test_missing_report_after_fix_round_nudged_once(self):
        # Catches: a fix round ending without a report skipping the nudge (only the dispatch path nudging).
        self.fake.verify_plan.write_text("1")   # the gate fails once: a fix round runs
        # dispatch ok -> gate fail -> fix1 no report -> nudge writes valid -> gate ok -> merge
        rest = self.fake.agent_writes({"a.go": "package a // nudged\n"})
        seen = []

        def seq(slot, argv, cwd):
            seen.append(argv)
            if len(seen) == 1:
                return self.fake.agent_writes({"a.go": "package a // mine\n"})(slot, argv, cwd)
            if len(seen) == 2:
                return self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None)(slot, argv, cwd)
            return rest(slot, argv, cwd)
        self.fake.agent = seq
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "merged"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)   # the gate-fail round counts; the nudge does not
        self.assertEqual(len(self.fake.harness_argvs()), 3)
        self.assertIn("report nudge", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
