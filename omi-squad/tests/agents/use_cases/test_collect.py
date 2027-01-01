"""Collect with fake ports: no run file is infra; a recorded run is read once (idempotent)."""
import json
import unittest
from pathlib import PurePosixPath

import helpers  # noqa: F401
from fake_ports import FakeBoard, FakeFeedback, FakeFiles, FakeState, FakeWarnings, fake_ports
from omi_squad.agents.use_cases.collect import collect, forward_usage_of_finished, record_runs
from omi_squad.shared.domain.squad import Squad


class CollectFakes(unittest.TestCase):
    def setUp(self):
        self.sq = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")
        self.board = FakeBoard()
        self.files = FakeFiles()

    def _run_file(self, session="s-1", n=1, report="Status: DONE\nRulings: none\n"):
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        data = {"type": "result", "subtype": "success", "is_error": False, "session_id": session,
                "total_cost_usd": 0.01, "duration_ms": 5, "num_turns": 1,
                "usage": {"input_tokens": 1, "output_tokens": 2}}
        self.files.write("OMI-2", f"run-{n}.json", json.dumps({"meta": meta, "stdout": json.dumps(data)}))
        if report is not None:
            self.files.write("OMI-2", "report.md", report)

    def test_collect_without_run_is_infra(self):
        ports = fake_ports(board=self.board, state=FakeState(), files=self.files)
        outcome = collect(ports, "OMI-2")
        self.assertEqual(outcome.kind, "infra")

    def _killed_run(self):
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        self.files.write("OMI-2", "run-1.json", json.dumps({"meta": meta, "stdout": ""}))

    def test_record_runs_ends_a_killed_run_and_moves_nothing(self):
        self._killed_run()
        state = FakeState()
        record_runs(fake_ports(board=self.board, state=state, files=self.files), "OMI-2")
        rows = [c[2] for c in self.board.calls if c[0] == "agent_run"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], "error")
        self.assertEqual(state.load("OMI-2")["recorded"], ["run-1.json"])
        self.assertEqual([c for c in self.board.calls if c[0] == "move_status"], [])

    def test_record_runs_once(self):
        self._killed_run()
        state = FakeState()
        ports = fake_ports(board=self.board, state=state, files=self.files)
        record_runs(ports, "OMI-2")
        record_runs(ports, "OMI-2")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "agent_run"]), 1)

    def test_record_runs_without_a_run_file(self):
        state = FakeState()
        record_runs(fake_ports(board=self.board, state=state, files=self.files), "OMI-2")
        self.assertEqual(self.board.calls, [])
        self.assertEqual(state.load("OMI-2")["recorded"], [])

    def test_collect_records_once_and_reads_report(self):
        self._run_file()
        state = FakeState()
        ports = fake_ports(board=self.board, state=state, files=self.files)
        outcome = collect(ports, "OMI-2")
        self.assertEqual(outcome.kind, "ok")
        self.assertEqual(state.load("OMI-2")["engineer_session"], "s-1")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "agent_run"]), 1)
        again = collect(ports, "OMI-2")
        self.assertEqual(again.kind, "ok")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "agent_run"]), 1)

    def test_latest_run_by_number_and_summary_from_finish(self):
        # Catches: run-10 sorted before run-2 (text order), or the summary losing the finished files.
        self._run_file(session="s-2", n=2)
        self._run_file(session="s-10", n=10)
        self.files.write("OMI-2", "finish.json", json.dumps({"files": ["a.go"]}))
        state = FakeState()
        self.assertEqual(collect(fake_ports(board=self.board, state=state, files=self.files), "OMI-2").kind,
                         "ok")
        self.assertEqual(state.load("OMI-2")["engineer_session"], "s-10")
        self.assertEqual(state.load("OMI-2")["recorded"], ["run-2.json", "run-10.json"])
        self.assertEqual(self.files.read("OMI-2", "summary.md"),
                         "# OMI-2 summary\n\n## Files changed\n\n- a.go\n\n## Rulings\n\nnone\n")

    def test_skipped_outside_finding_released_with_marker(self):
        # Catches: an outside skip released without --outside (it would be matched to the next task again),
        # or one plain skip sharing/merging the call with it.
        planned = [{"key": "F-3", "status": "planned", "fixed_by": "OMI-2"},
                   {"key": "F-4", "status": "planned", "fixed_by": "OMI-2"},
                   {"key": "F-5", "status": "planned", "fixed_by": "OMI-2"}]
        board = FakeBoard(findings=planned)
        self._run_file(report="Status: DONE\n"
                              "Ruling: skip F-3 outside Files: omi-squad/x.py\n"
                              "Ruling: skip F-4 too wide\n"
                              "Ruling: skip F-5 outside Files: omi-squad/x.py\n")
        outcome = collect(fake_ports(board=board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        releases = [(action, *args) for kind, action, args in board.calls if kind == "finding" and action == "release"]
        self.assertIn(("release", "F-3", "F-5", "--outside", "omi-squad/x.py"), releases)
        self.assertIn(("release", "F-4"), releases)
        self.assertEqual(len(releases), 2)

    def test_already_fixed_is_dismissed_and_other_skips_released(self):
        # Catches: an "already fixed" finding released for the next task, or dismissed without the reason.
        planned = [{"key": "F-3", "status": "planned", "fixed_by": "OMI-2"},
                   {"key": "F-4", "status": "planned", "fixed_by": "OMI-2"}]
        board = FakeBoard(findings=planned)
        self._run_file(report="Status: DONE\nRuling: skip F-3 already fixed\nRuling: skip F-4 too wide\n")
        outcome = collect(fake_ports(board=board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        calls = [(action, *args) for kind, action, args in board.calls
                 if kind == "finding" and action in ("release", "dismiss")]
        self.assertEqual(calls, [("dismiss", "F-3", "--reason", "already fixed (OMI-2)"), ("release", "F-4")])

    def test_no_report_file(self):
        self._run_file(report=None)
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "no_report")

    def _no_result_run(self, report, timed_out=True):
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        record = {"meta": meta, "stdout": "half "}
        if timed_out:
            record["timed_out"] = True
        self.files.write("OMI-2", "run-1.json", json.dumps(record))
        if report is not None:
            self.files.write("OMI-2", "report.md", report)

    def test_no_json_result_with_valid_report_is_finished(self):
        # Catches: a finished-but-hung engineer run (report written, no result line) stopping `infra`
        # instead of being read as finished.
        self._no_result_run("Status: DONE\nRulings: none\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "ok", outcome.detail)

    def _opencode_hung_run(self, timed_out):
        # opencode-style stdout: streamed events carrying a sessionID, no step_finish stop — the run
        # parsed as not-ok WITH a session, so only the timed_out flag can let it through.
        meta = {"profile": "engineer", "harness": "opencode", "model": "m1", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        events = [{"type": "step_start", "sessionID": "oc-1", "timestamp": 1.0, "part": {}},
                  {"type": "text", "sessionID": "oc-1", "timestamp": 2.0, "part": {"text": "writing"}}]
        record = {"meta": meta, "stdout": "\n".join(json.dumps(e) for e in events)}
        if timed_out:
            record["timed_out"] = True
        self.files.write("OMI-2", "run-1.json", json.dumps(record))
        self.files.write("OMI-2", "report.md", "Status: DONE\nRulings: none\n")

    def test_opencode_hung_with_flag_and_report_is_finished(self):
        # Catches: a finished-but-hung opencode run (session set, no finish) stopping `infra` though
        # agent_run marked it timed_out and it wrote a DONE report.
        self._opencode_hung_run(timed_out=True)
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "ok", outcome.detail)

    def test_opencode_hung_without_flag_stays_infra(self):
        # Catches: a not-finished opencode run (no timed_out flag) being read as finished on its report.
        self._opencode_hung_run(timed_out=False)
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "infra")

    def test_cut_off_run_is_cut_off_outcome(self):
        # Catches: a run the adapter flags cut_off (last step ended `length`) collected as a plain `infra`,
        # so the pipeline's one resume in the same session never happens (OMI-304).
        meta = {"profile": "engineer", "harness": "opencode", "model": "m1", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        events = [{"type": "step_start", "sessionID": "oc-1", "part": {}},
                  {"type": "step_finish", "sessionID": "oc-1",
                   "part": {"reason": "length", "cost": 0,
                            "tokens": {"input": 10, "output": 2, "reasoning": 32000,
                                       "cache": {"read": 0, "write": 0}}}}]
        record = {"meta": meta, "stdout": "\n".join(json.dumps(e) for e in events)}
        self.files.write("OMI-2", "run-1.json", json.dumps(record))
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "cut_off")
        self.assertEqual(outcome.detail, "output limit: 32000 reasoning + 2 output tokens in one step")

    def test_cut_off_reviewer_run_stays_infra(self):
        # Catches: a reviewer (or quality-control) run cut off by the output limit collected as `cut_off`,
        # a kind only the engineer's pipeline handles: the review stop is never parked at waiting and the
        # item is left at reviewing with nobody resuming it.
        meta = {"profile": "reviewer", "harness": "opencode", "model": "m1", "effort": "medium",
                "account": "A", "slot": "reviewer", "role": "reviewer", "run_id": 1}
        events = [{"type": "step_finish", "sessionID": "oc-1",
                   "part": {"reason": "length", "cost": 0,
                            "tokens": {"input": 10, "output": 2, "reasoning": 32000,
                                       "cache": {"read": 0, "write": 0}}}}]
        record = {"meta": meta, "stdout": "\n".join(json.dumps(e) for e in events)}
        self.files.write("OMI-2", "run-1.json", json.dumps(record))
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual(outcome.detail, "output limit: 32000 reasoning + 2 output tokens in one step")

    def test_a_model_down_stop_read_back_names_the_model(self):
        # Catches: a forced profile's stop, which collect reads back, not saying which model is down.
        meta = {"profile": "engineer", "harness": "opencode", "model": "vendor/m1", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        event = {"type": "error", "sessionID": "s-1",
                 "error": {"data": {"statusCode": 503, "message": "upstream failed"}}}
        self.files.write("OMI-2", "run-1.json", json.dumps({"meta": meta, "stdout": json.dumps(event)}))
        outcome = collect(fake_ports(board=self.board, files=self.files), "OMI-2")
        self.assertEqual((outcome.kind, outcome.detail), ("infra", "HTTP 503 from vendor/m1: upstream failed"))

    def test_no_json_result_without_report_stays_infra(self):
        # Catches: a no-result run with no report being read as finished instead of `infra`.
        self._no_result_run(None)
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "infra")

    def test_failed_result_line_with_session_stays_infra(self):
        # Catches: a run that printed a FAILED result line (session present) being let through on its
        # report; only a run with NO result line (finished-but-hung) may go through.
        meta = {"profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": "engineer", "role": "engineer", "run_id": 1}
        data = {"type": "result", "subtype": "error_max_turns", "is_error": True, "session_id": "s-1",
                "total_cost_usd": 0.01, "duration_ms": 5, "num_turns": 1, "result": "hit max turns",
                "usage": {"input_tokens": 1, "output_tokens": 2}}
        self.files.write("OMI-2", "run-1.json", json.dumps({"meta": meta, "stdout": json.dumps(data)}))
        self.files.write("OMI-2", "report.md", "Status: DONE\nRulings: none\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual(outcome.kind, "infra")

    def _failed_run(self, role="engineer", report=None):
        meta = {"profile": role, "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": role, "role": role, "run_id": 1}
        data = {"type": "result", "subtype": "error_max_turns", "is_error": True, "session_id": "s-1",
                "total_cost_usd": 0.01, "duration_ms": 5, "num_turns": 1, "result": "hit max turns",
                "usage": {"input_tokens": 1, "output_tokens": 2}}
        self.files.write("OMI-2", "run-1.json", json.dumps({"meta": meta, "stdout": json.dumps(data)}))
        if report is not None:
            self.files.write("OMI-2", "report.md", report)

    def test_failed_engineer_with_done_report_and_finished_is_ok(self):
        self._failed_run(report="Status: DONE\nRulings: none\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2", finished=True)
        self.assertEqual(outcome.kind, "ok", outcome.detail)

    def test_failed_engineer_with_blocked_question_and_finished_is_blocked(self):
        self._failed_run(report="Status: BLOCKED\nRulings: none\nQuestion: which port?\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2", finished=True)
        self.assertEqual((outcome.kind, outcome.detail), ("blocked", "which port?"))

    def test_failed_engineer_without_valid_report_and_finished_is_infra(self):
        for report in (None, "Status: UNKNOWN\n"):
            with self.subTest(report=report):
                files = FakeFiles()
                self.files = files
                self._failed_run(report=report)
                outcome = collect(fake_ports(board=self.board, state=FakeState(), files=files),
                                  "OMI-2", finished=True)
                self.assertEqual((outcome.kind, outcome.detail), ("infra", "error_max_turns: hit max turns"))

    def test_failed_engineer_with_done_report_without_finished_is_infra(self):
        self._failed_run(report="Status: DONE\nRulings: none\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2")
        self.assertEqual((outcome.kind, outcome.detail), ("infra", "error_max_turns: hit max turns"))

    def test_failed_reviewer_with_done_report_and_finished_is_infra(self):
        self._failed_run(role="reviewer", report="Status: DONE\nRulings: none\n")
        outcome = collect(fake_ports(board=self.board, state=FakeState(), files=self.files), "OMI-2", finished=True)
        self.assertEqual((outcome.kind, outcome.detail), ("infra", "error_max_turns: hit max turns"))


ISSUE = "# omi-squad: gate ignores verify paths\n\n## What happened\n\nIt ran nothing.\n"


class CollectForwardsIssues(unittest.TestCase):
    """collect forwards framework-issues.md after every run, and the outcome never changes."""

    def _files(self, role, report, issues):
        files = FakeFiles()
        meta = {"profile": role, "harness": "claudecode", "model": "sonnet", "effort": "medium",
                "account": "A", "slot": role, "role": role, "run_id": 1}
        data = {"type": "result", "subtype": "success", "is_error": False, "session_id": "s-1",
                "total_cost_usd": 0.01, "duration_ms": 5, "num_turns": 1,
                "usage": {"input_tokens": 1, "output_tokens": 2}}
        files.write("OMI-2", "run-1.json", json.dumps({"meta": meta, "stdout": json.dumps(data)}))
        if report is not None:
            files.write("OMI-2", "report.md", report)
        if issues:
            files.write("OMI-2", "framework-issues.md", ISSUE)
        return files

    def _collect(self, files, feedback):
        warnings = FakeWarnings()
        outcome = collect(fake_ports(board=FakeBoard(), state=FakeState(), files=files, feedback=feedback,
                                     warnings=warnings), "OMI-2")
        return outcome, warnings.lines

    def test_outcome_same_with_and_without_the_file(self):
        # Catches: forwarding changing a run's outcome, or skipped on a blocked or reviewer run.
        cases = {"ok engineer": ("engineer", "Status: DONE\nRulings: none\n"),
                 "blocked engineer": ("engineer", "Status: BLOCKED\nRulings: none\nQuestion: which?\n"),
                 "reviewer": ("reviewer", None)}
        for name, (role, report) in cases.items():
            with self.subTest(name):
                plain, _ = self._collect(self._files(role, report, False), FakeFeedback())
                feedback = FakeFeedback()
                files = self._files(role, report, True)
                outcome, lines = self._collect(files, feedback)
                self.assertEqual(outcome, plain)
                self.assertEqual(lines, ["OMI-2 reported to omi-framework: OMI-101 (new)"])
                self.assertEqual(files.read("OMI-2", "framework-issues-sent-1.md"), ISSUE)

    def test_forwarded_on_infra_and_a_failing_board_never_raises(self):
        from omi_squad.shared.domain.errors import InfraError
        files = FakeFiles()
        files.write("OMI-2", "framework-issues.md", ISSUE)
        outcome, lines = self._collect(files, FakeFeedback([InfraError("busy")]))
        self.assertEqual(outcome.kind, "infra")
        self.assertEqual(lines, ["OMI-2 framework issue not sent (busy): runs/OMI-2/framework-issues.md"])
        self.assertEqual(files.read("OMI-2", "framework-issues.md"), ISSUE)


    def test_a_raising_feedback_or_file_port_keeps_the_outcome(self):
        # Catches: an unexpected error while forwarding replacing the run's outcome with a traceback.
        class Broken(FakeFiles):
            def exists(self, key, name):
                if name.startswith("framework-issues-sent-"):
                    raise RuntimeError("disk gone")
                return super().exists(key, name)

        report = "Status: DONE\nRulings: none\n"
        plain, _ = self._collect(self._files("engineer", report, False), FakeFeedback())
        outcome, lines = self._collect(self._files("engineer", report, True), FakeFeedback([RuntimeError("boom")]))
        self.assertEqual(outcome, plain)
        self.assertIn("framework issue not sent (boom)", lines[0])
        broken = Broken()
        broken.runs = self._files("engineer", report, True).runs
        outcome, lines = self._collect(broken, FakeFeedback())
        self.assertEqual(outcome, plain)
        self.assertIn("framework issues not forwarded (disk gone)", lines[0])


class CollectWarnsOfLostUsage(unittest.TestCase):
    def test_a_board_that_refuses_the_usage_events_is_warned_of(self):
        # Catches: the lost quota samples going unsaid, or the board's error failing a finished run.
        from omi_squad.shared.domain.errors import InfraError

        class Busy(FakeBoard):
            def usage(self, account, event_line):
                raise InfraError("busy")

        warnings = FakeWarnings()
        forward_usage_of_finished(fake_ports(board=Busy(), warnings=warnings), "OMI-2", "A",
                                  {"rate_limit_events": ["{}"]})
        self.assertEqual(warnings.lines, ["OMI-2: usage events of A not recorded: busy"])


if __name__ == "__main__":
    unittest.main()
