"""max_attempts: the limit, its refusals and `fix --retry`."""
from unittest import mock

from fake_squad import PipelineBase
from helpers import git, run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases.gate import gate
from omi_squad.pipeline.use_cases.run import run
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError, SquadError


class Exhausted(PipelineBase):
    squad = {"maxAttempts": 2}

    def test_attempts_exhausted(self):
        finding = self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "1",
                                     "--severity", "nit", "--text", "name")["keys"][0]
        self.fake.verify_plan.write_text("1 1 1 1")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual([(s.kind, s.detail) for s in stops],
                         [("max_attempts", "attempts 2/2: retry with 'omi_squad.py fix OMI-2 <file> --retry'")])
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertEqual(self.board.finding("show", finding)["status"], "open")
        self.assertEqual(len(self.fake.harness_argvs()), 3)

    def _exhausted(self):
        """OMI-2 parked at max_attempts; returns (attempts, run files, harness runs) before any retry."""
        self.fake.verify_plan.write_text("1 1 1 1")
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "max_attempts")])
        self.assertTrue(stops[0].detail.startswith("attempts 2/2"), stops[0].detail)
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual(state["last_stop"], "max_attempts")
        return (state["attempts"], sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")),
                len(self.fake.harness_argvs()))

    def test_fix_at_limit_refused_without_counting(self):
        # Catches: a refused `fix` at the limit counting as an attempt (attempts climbing 2/2 to 5).
        attempts, run_files, harness = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual([(s.kind, s.detail) for s in stops],
                         [("max_attempts", f"attempts {attempts}/2: retry with "
                                           f"'omi_squad.py fix OMI-2 <file> --retry'")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)
        self.assertEqual(len(self.fake.harness_argvs()), harness)   # the engineer was not resumed
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")

    def test_retry_resets_attempts_and_merges(self):
        # Catches: no way back from max_attempts when develop was red, or a retry losing session, branch or locks.
        attempts, _, harness = self._exhausted()
        self.assertNotEqual(self.board.call("locks"), [])
        self.assertIn("task/OMI-2", git(self.fake.hub(), "branch"))
        self.fake.verify_plan.write_text("0")   # develop fixed: the retry round's gate passes first time
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        self.board.move_status = mock.Mock(wraps=self.board.move_status)
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn("in_progress", [c.args[1] for c in self.board.move_status.call_args_list])
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("done", "done"))
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(len(self.fake.harness_argvs()), harness + 1)   # exactly one engineer round
        self.assertIn("--resume", self.fake.harness_argvs()[-1])        # the same session went on

    def _retry_after_last_stop(self, last_stop):
        self._exhausted()
        state = RunState(self.sq).load("OMI-2")
        state["last_stop"] = last_stop
        RunState(self.sq).save("OMI-2", state)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        # the retry reset, then this counted round ran: attempts == 1, not 3
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn("retry: attempts reset by main (was 2)",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_retry_resets_at_limit_after_infra_stop(self):
        # Catches: `fix --retry` refusing to reset a task at the limit because its last stop was infra.
        self._retry_after_last_stop("infra")

    def test_retry_resets_at_limit_after_quota_stop(self):
        # Catches: `fix --retry` refusing to reset a task at the limit because its last stop was quota.
        self._retry_after_last_stop("quota")

    def test_retry_ignored_outside_max_attempts(self):
        # Catches: `--retry` after an ordinary findings stop quietly wiping the counter, so the limit never fires.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error",
                                                       "shared.go:L1: risk: unchecked error", "No findings.")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"])), [("OMI-3", "findings")])
        # Catches: a fix round that commits nothing slipping past the gate instead of being refused.
        ok, text, _ = gate(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-3")
        self.assertFalse(ok)
        self.assertTrue(text.startswith("The gate refused the change: the branch has no new commit "
                                        "since the last review ("), text)
        self.assertIn("scope: FAIL unchanged since review",
                      (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-3"], start="fix",
                                                 message_file="/runs/OMI-3/fix-1.md")), [("OMI-3", "findings")])
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["attempts"], state["last_stop"]), (1, "findings"))
        (self.fake.runs("OMI-3") / "fix-2.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked again\n"})
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix",
                             message_file="/runs/OMI-3/fix-2.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual(state["attempts"], 2)   # a plain counted fix round, no reset
        self.assertFalse(state.get("retries"))

    def test_retry_line_survives_gate_fail_then_done(self):
        # Catches: the retry line written before the gate loop, wiped by the next valid report's collect
        # (which rewrites summary.md wholesale), so a retry whose first gate fails leaves no trace.
        self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("1 0")   # the retry round's first gate fails; the engineer's next passes
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        summary = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
        self.assertEqual(summary.count("retry: attempts reset by main (was 2)"), 1)

    def test_retry_infra_error_keeps_trace(self):
        # Catches: a retry round dying with InfraError leaving attempts reset with no trace in summary.md/state.
        attempts, _, _ = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        with mock.patch.object(agents_dispatch_mod, "resume", mock.Mock(side_effect=InfraError("slot gone"))):
            stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                                 message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # reset, and the infra round refunds
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(RunState(self.sq).load("OMI-2").get("retries"), [attempts])

    def test_run_dispatches_after_retry_errored_below_limit(self):
        # Catches: `run` refusing a task whose last_stop is max_attempts but whose attempts were reset by a
        # retry that then errored (SquadError -> _free_unstarted leaves last_stop, attempts == 1).
        attempts, _, harness = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        with mock.patch.object(agents_dispatch_mod, "resume", mock.Mock(side_effect=SquadError("resume refused"))):
            stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                                 message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "refused")])
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["attempts"], state["last_stop"]), (1, "max_attempts"))
        self.fake.verify_plan.write_text("0")   # the dispatch's gate passes first time
        stops = run(self.ports(), self.sq, ["OMI-2"])   # dispatch goes ahead, not refused
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(len(self.fake.harness_argvs()), harness + 1)

    def test_run_at_limit_refused_without_counting(self):
        # Catches: `run` dispatching a task parked at max_attempts, or counting the refusal.
        attempts, run_files, harness = self._exhausted()
        stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "max_attempts")])
        self.assertIn("--retry", stops[0].detail)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)
        self.assertEqual(len(self.fake.harness_argvs()), harness)

    def test_cli_fix_at_limit_without_retry_is_refused(self):
        # Catches: CLI `fix` without --retry spending attempts at the limit instead of refusing (exit 10).
        attempts, run_files, _ = self._exhausted()
        message = self.sq.root / "again.md"
        message.write_text("try again\n", encoding="utf-8")
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(message))
        self.assertEqual(code, 10, err)
        self.assertIn("max_attempts", out)
        self.assertIn("--retry", out)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)

    def test_cli_fix_retry_is_accepted(self):
        # Catches: `fix --retry` rejected by the parser, or not resetting a task stopped at max_attempts.
        attempts, _, _ = self._exhausted()
        message = self.sq.root / "again.md"
        message.write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")   # develop fixed: the retry round's gate passes first time
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(message), "--retry")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip().startswith("OMI-2 merged:"), out)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
