"""run_task: the one free nudge for a missing report; its run-folder files (and review's) through `p.runs`."""
import dataclasses
import json
import re
import unittest
from unittest import mock
from types import SimpleNamespace

from fake_ports import FakeBoard, FakeFiles, FakeState, lint_payload, pipeline_fake_ports, violation
from fake_squad import PipelineBase, ReviewAgents
from omi_squad.agents.domain.report import Outcome
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases import run_task as run_task_use
from omi_squad.pipeline.use_cases.review import review
from omi_squad.pipeline.use_cases.run_task import _log_nudge, _log_retry, _names, _scope_stop, _stop, run_task
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError
from omi_squad.shared.domain.paths import runs_dir


class FailedRoundsProfile(PipelineBase):
    """Two failed gate rounds move the next engineer run to another profile of the level, unless main named one."""

    def _two_gate_failures(self, profile=None):
        self.board.call("squad-config", "profile", "add", "eng-b", "--role", "engineer",
                        "--model", "sonnet", "--effort", "low", "--level", "low")
        self.fake.verify_plan.write_text("1 1")
        stop = run_task(self.ports(), self.sq, "OMI-2", profile=profile)
        self.assertEqual(stop.kind, "merged", stop.detail)
        return [r["profile"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]
                if r["slot"] == "engineer"]

    def test_two_gate_failures_move_the_third_engineer_run_to_the_other_profile(self):
        # Catches: the third engineer run staying on the profile that failed twice.
        self.assertEqual(self._two_gate_failures(), ["engineer-low", "engineer-low", "eng-b"])

    def test_named_profile_stays_after_two_gate_failures(self):
        # Catches: `run --profile A` not recorded in state, so the gate rounds switch away from A.
        self.assertEqual(self._two_gate_failures(profile="engineer-low"),
                         ["engineer-low", "engineer-low", "engineer-low"])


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

    CUT_OFF = "output limit: 32000 reasoning + 2 output tokens in one step"

    def _cut_off_ports(self, outcomes):
        """A PipelineBase run_task whose agents play back `outcomes`: first the dispatcher, then resumes."""

        class Agents:
            def __init__(self, real):
                self.real = real
                self.outcomes, self.dispatched, self.resumed = list(outcomes), 0, []

            def __getattr__(self, name):
                return getattr(self.real, name)

            def dispatch(self, key, profile, model, effort):
                self.dispatched += 1
                return self.outcomes.pop(0)

            def resume(self, key, message_file, profile=None, prefer=None):
                self.resumed.append(message_file)
                return self.outcomes.pop(0)

        ports = self.ports()
        agents = Agents(ports.agents)
        return dataclasses.replace(ports, agents=agents), agents

    def test_fix_profile_reaches_resume(self):
        # Catches: `fix --profile` dropped between run_task's fix start and the agents port.
        ports, agents = self._cut_off_ports([Outcome("infra", "stop here")])
        seen = []
        agents.resume = lambda key, message_file, profile=None, prefer=None: seen.append(profile) or Outcome("infra", "x")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("again\n", encoding="utf-8")
        run_task(ports, self.sq, "OMI-2", start="fix", profile="eng-b", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(seen, ["eng-b"])

    def test_cut_off_run_is_resumed_once(self):
        from helpers import git
        # Catches: an OpenCode step cut off by the output limit stopping at infra instead of one free resume
        # in the same session with the smaller-steps prompt (OMI-304: one resume was enough).
        ports, agents = self._cut_off_ports([Outcome("cut_off", self.CUT_OFF), Outcome("ok", "")])
        seen = []

        def resume(key, message_file, profile=None, prefer=None):
            seen.append((message_file, (self.fake.runs("OMI-2") / "cutoff-resume.md").read_text(encoding="utf-8")))
            cwd = self.fake.host
            (cwd / "a.go").write_text("package a // mine\n", encoding="utf-8")
            git(cwd, "add", "-A")
            git(cwd, "commit", "-q", "-m", "feat: OMI-2")
            git(cwd, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
                "HEAD:refs/heads/task/OMI-2")
            (self.fake.runs("OMI-2") / "report.md").parent.mkdir(parents=True, exist_ok=True)
            (self.fake.runs("OMI-2") / "report.md").write_text(
                "Status: DONE\nRulings: none\n", encoding="utf-8")
            return Outcome("ok", "")

        agents.resume = resume
        stop = run_task(ports, self.sq, "OMI-2")
        self.assertEqual([m for m, _ in seen], ["/runs/OMI-2/cutoff-resume.md"])
        self.assertIn("smaller steps", seen[0][1])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # the resume is not an attempt
        self.assertTrue(stop is not None and stop.kind == "merged", stop)

    def test_counted_round_cut_off_then_quota_gives_attempt_back(self):
        # Catches: a counted gate-fail round cut off by the output limit whose free resume then hits a
        # usage limit keeping the attempt: the round ends as quota with attempts spent, so the next run
        # hits max_attempts instead of resuming (an infra/quota failure is never an attempt).
        from omi_squad.pipeline.use_cases.fix_round import fix_round
        from omi_squad.pipeline.use_cases.run_task import _nudge_no_report
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("the gate failed\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state["attempts"] = self.sq.max_attempts - 1   # the counted round spends the last attempt
        RunState(self.sq).save("OMI-2", state)
        ports, agents = self._cut_off_ports(
            [Outcome("cut_off", self.CUT_OFF), Outcome("quota", "every subscription resting")])
        # The first resume (the counted round itself) is cut_off; the free cut-off resume hits quota.
        seen = []

        def resume(key, message_file, profile=None, prefer=None):
            seen.append(message_file)
            return agents.outcomes.pop(0)

        agents.resume = resume
        stop = _nudge_no_report(ports, self.sq, "OMI-2",
                                fix_round(ports, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md"),
                                counted=True)
        self.assertEqual((stop.key, stop.kind, stop.detail),
                         ("OMI-2", "quota", "every subscription resting"))
        self.assertEqual(seen, ["/runs/OMI-2/fix-1.md", "/runs/OMI-2/cutoff-resume.md"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts - 1)

    def test_second_cut_off_stops_as_infra(self):
        # Catches: a second output-limit cut-off resuming again instead of stopping as infra with the named
        # error, or a first cut-off counted as an attempt.
        ports, agents = self._cut_off_ports(
            [Outcome("cut_off", self.CUT_OFF), Outcome("cut_off", self.CUT_OFF)])
        stop = run_task(ports, self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-2", "infra", self.CUT_OFF))
        self.assertEqual(agents.resumed, ["/runs/OMI-2/cutoff-resume.md"])   # exactly one resume
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)


class ProofNudge(PipelineBase):
    """A DONE report without proof on a medium or high risk task goes back to the engineer once, uncounted."""
    NUDGE = "/runs/OMI-2/proof-nudge.md"

    def _run(self, *rounds, risk="medium", **opts):
        """run_task of OMI-2; engineer run n writes its report with `rounds[n]` (agent_writes options, last repeats)."""
        self.board.call("edit", "OMI-2", "--risk", risk)
        agents = [self.fake.agent_writes({"a.go": f"package a // {n}\n"}, **r) for n, r in enumerate(rounds)]
        self.fake.agent = lambda *args: (agents.pop(0) if len(agents) > 1 else agents[0])(*args)
        return run_task(self.ports(), self.sq, "OMI-2", **opts)

    def _messages(self):
        """The message file of every engineer resume, in order."""
        return [re.search(r"/runs/OMI-2/[\w-]+\.md", " ".join(argv)).group(0) for argv in self.fake.harness_argvs()[1:]]

    def _attempts(self):
        return RunState(self.sq).load("OMI-2")["attempts"]

    def test_no_proof_is_asked_for_once_then_goes_on(self):
        # Catches: a report without proof reaching the gate unasked, asked for twice, or counted as an attempt.
        for risk in ("medium", "high"):
            with self.subTest(risk=risk):
                self.tearDown()
                self.setUp()
                stop = self._run({"proof": ()}, risk=risk)   # the second report has no proof either
                self.assertEqual(stop.kind, "merged", stop.detail)
                self.assertEqual((self._messages(), self._attempts()), ([self.NUDGE], 0))
                self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)

    def test_nudge_asks_for_the_whole_report_with_proof(self):
        # Catches: a nudge that does not say where the report goes or what it must hold.
        seen = []
        self._run({"proof": ()}, {"also": lambda key, cwd: seen.append(
            (self.fake.runs(key) / "proof-nudge.md").read_text(encoding="utf-8"))})
        self.assertIn("/runs/OMI-2/report.md", seen[0])
        self.assertIn("`Proof:`", seen[0])

    def test_later_fix_round_is_not_nudged_again(self):
        # Catches: every fix round without proof costing one more engineer run.
        self.fake.verify_plan.write_text("1")   # the gate fails once: a fix round runs
        stop = self._run({"proof": ()})
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual((self._messages(), self._attempts()), ([self.NUDGE, "/runs/OMI-2/gate-fail-1.md"], 1))

    def test_low_risk_or_a_given_reason_is_not_nudged(self):
        for risk, proof in (("low", ()), ("medium", ("none (docs only)",))):
            with self.subTest(risk=risk):
                self.tearDown()
                self.setUp()
                stop = self._run({"proof": proof}, risk=risk)
                self.assertEqual((stop.kind, self._messages()), ("merged", []), stop.detail)

    def test_nudge_run_without_a_report_gets_the_missing_report_resume(self):
        # Catches: a proof nudge that loses the report going to the gate, or stopping for main at once.
        stop = self._run({"proof": ()}, {"status": None}, {})
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual((self._messages(), self._attempts()), ([self.NUDGE, "/runs/OMI-2/report-nudge.md"], 0))

    def test_nudge_run_that_stops_ends_the_pipeline(self):
        # Catches: the stop of the nudge run dropped, so blocked work goes to the gate.
        stop = self._run({"proof": ()}, {"status": "BLOCKED", "question": "which?"})
        self.assertEqual((stop.kind, stop.detail), ("blocked", "which?"))

    def test_manual_gate_result_or_an_undone_report_is_not_nudged(self):
        # Catches: a passed manual gate thrown away by a new engineer run, or proof asked of a blocked report.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        folder = self.fake.runs("OMI-2")
        folder.mkdir(parents=True, exist_ok=True)
        passed, reached = (True, "", [], None), Stop("OMI-2", "findings", "review reached")
        for status, result in (("DONE", passed), ("BLOCKED", None)):
            with self.subTest(status=status), mock.patch.object(run_task_use, "gate", return_value=passed), \
                    mock.patch.object(run_task_use, "review", return_value=reached):
                (folder / "report.md").write_text(f"Status: {status}\nRulings: none\n", encoding="utf-8")
                stop = run_task(self.ports(), self.sq, "OMI-2", start="gate", gate_result=result)
                self.assertEqual((stop.detail, self.fake.harness_argvs()), ("review reached", []))

    PROOF = ("a.go:1 x -> t.py::t failed",)
    UNPROVEN = ("omi-lint found new branches without a `Proof:` line:",
                "- a.py:4: [unproven-branch] new refusal branch has no Proof line "
                "→ prove it, or say in the report why it needs no proof",
                "For each that is a check, limit, permission or error branch: remove or change it, run the test "
                "that covers it, see that test fail, and restore the code. Where no test fails, write one that "
                "does and commit it. Then write /runs/OMI-2/report.md again in full with a `Proof:` line for "
                "each, and a line `Proof: none (<path>:<line> <why>)` for each one that needs no proof.")

    def _unproven(self, *lines, **extra):
        return lint_payload(unproven=[
            violation("unproven-branch", "a.py", "new refusal branch has no Proof line", line=n,
                      fix="prove it, or say in the report why it needs no proof")
            for n in lines], **extra)

    def _capture_nudge(self, rounds, *lines, **extra):
        """Run with `self.fake.engineer_lint_plan` starting with the given unproven branches; return the message."""
        seen = []
        first, rest = rounds
        self.fake.engineer_lint_plan = [self._unproven(*lines, **extra)]
        stop = self._run(first, {**rest, "also": lambda key, cwd: seen.append(
            (self.fake.runs(key) / "proof-nudge.md").read_text(encoding="utf-8"))})
        return stop, seen[0]

    def test_unproven_branch_is_asked_for_once_with_the_proof_message(self):
        # Catches: an unproven branch reaching the gate unasked, counted as an attempt, or nudged without its lines.
        stop, message = self._capture_nudge(({"proof": self.PROOF}, {"proof": self.PROOF}), 4)
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual((self._messages(), self._attempts()), ([self.NUDGE], 0))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        self.assertEqual(message.splitlines(), list(self.UNPROVEN))

    def test_second_report_leaving_it_unproven_goes_to_the_gate(self):
        # Catches: asking for missing proofs twice when the engineer did not add them on the first resume.
        self.fake.engineer_lint_plan = [self._unproven(4), self._unproven(4)]
        stop = self._run({"proof": self.PROOF}, {"proof": self.PROOF})
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual((self._messages(), self._attempts()), ([self.NUDGE], 0))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)

    def test_low_risk_is_not_nudged_for_an_unproven_branch(self):
        # Catches: an unproven branch resuming an engineer on a low risk task.
        self.fake.engineer_lint_plan = [self._unproven(4)]
        stop = self._run({"proof": self.PROOF}, risk="low")
        self.assertEqual((stop.kind, self._messages()), ("merged", []), stop.detail)

    def test_no_lint_result_or_one_without_unproven_is_not_nudged(self):
        # Catches: an older omi-lint's JSON without `unproven` (or no result at all) asking for proofs anyway.
        for kind in ("without-key", "no-file"):
            with self.subTest(kind=kind):
                self.tearDown()
                self.setUp()
                if kind == "without-key":
                    self.fake.engineer_lint_plan = [lint_payload()]
                    stop = self._run({"proof": self.PROOF})
                else:
                    with mock.patch("omi_squad.agents.use_cases.agent_run.lint_job",
                                    return_value=("gate_job", "no-such-lint-job")):
                        stop = self._run({"proof": self.PROOF})
                self.assertEqual((stop.kind, self._messages()), ("merged", []), stop.detail)

    def test_violations_and_an_unproven_branch_proof_message_first_then_the_new_result(self):
        # Catches: `return_lint` eating the proof request, or reading the first run's result after the resume.
        first = violation("hidden-test", "a_test.go", "pytest cannot collect test_b")
        second = violation("lost-tests", "b_test.go", "loses 5 test definitions (-5 +0)")
        seen = []
        self.fake.engineer_lint_plan = [self._unproven(4, change=[first]), lint_payload(second)]
        stop = self._run(
            {"proof": self.PROOF},
            {"proof": self.PROOF, "also": lambda key, cwd: seen.append(
                (self.fake.runs(key) / "proof-nudge.md").read_text(encoding="utf-8"))},
            {"proof": self.PROOF, "also": lambda key, cwd: seen.append(
                (self.fake.runs(key) / "lint-1.md").read_text(encoding="utf-8"))})
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual((self._messages(), self._attempts()),
                         ([self.NUDGE, "/runs/OMI-2/lint-1.md"], 0))
        self.assertEqual(seen[0].splitlines(), list(self.UNPROVEN))
        self.assertIn("b_test.go", seen[1])
        self.assertNotIn("a_test.go", seen[1])

    def test_unproven_resume_that_ends_at_quota_keeps_the_one_request(self):
        # Catches: a quota stop on the proof resume using up the task's one request, or not being returned.
        self.fake.engineer_lint_plan = [self._unproven(4)]
        with mock.patch.object(run_task_use.fix_round_use, "fix_round",
                               side_effect=[Stop("OMI-2", "quota", "resting")]):
            stop = self._run({"proof": self.PROOF})
        self.assertEqual((stop.kind, stop.detail), ("quota", "resting"))
        self.assertNotIn("proof_nudged", RunState(self.sq).load("OMI-2"))
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual(self._messages()[-1], self.NUDGE)

    def test_quota_stop_while_the_proof_is_asked_for_costs_no_second_request(self):
        # Catches (F-393): the round a usage limit stopped, given again by the next `run`, asking for the
        # proof a second time once its report still lacks it.
        self.fake.engineer_lint_plan = [self._unproven(4)]
        with mock.patch.object(run_task_use.fix_round_use, "fix_round",
                               side_effect=[Stop("OMI-2", "quota", "resting")]):
            stop = self._run({"proof": self.PROOF}, {"proof": ()})   # the round again writes no proof either
        self.assertEqual((stop.kind, stop.detail), ("quota", "resting"))
        self.assertNotIn("proof_nudged", RunState(self.sq).load("OMI-2"))
        # what the real round and stop saved (a mocked fix_round writes no state): the next `run` gives it again
        state = RunState(self.sq).load("OMI-2")
        state.update(round_file="proof-nudge.md", round_counted=False, stage_before_wait="fixing")
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "ready")
        self.board.move_status("OMI-2", "todo")
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual(self._messages(), [self.NUDGE])   # the round again, never a second request

    def test_infra_stop_while_the_proof_is_asked_for_costs_no_second_request(self):
        # Catches (F-393): the `gate` an infra stop names (the round died after the engineer wrote its
        # report) asking for the proof a second time when the report still lacks it.
        self.fake.engineer_lint_plan = [self._unproven(4)]
        with mock.patch.object(run_task_use.fix_round_use, "fix_round",
                               side_effect=[InfraError("docker down")]):
            with self.assertRaises(InfraError):
                self._run({"proof": self.PROOF})
        self.assertNotIn("proof_nudged", RunState(self.sq).load("OMI-2"))
        # what the round and the stop saved: the nudge round's report (no proof), parked at infra
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(last_stop="infra", round_file="proof-nudge.md", round_counted=False,
                     stage_before_wait="fixing")
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        ports = self.ports()
        agents = mock.Mock(wraps=ports.agents)
        agents.rescue = mock.Mock()   # the work is on the hub already; the rescue is another test's
        stop = run_task(dataclasses.replace(ports, agents=agents), self.sq, "OMI-2", start="recover")
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual(self._messages(), [])   # no second request after the one the round took

    def test_twenty_five_unproven_branches_show_twenty_and_the_count(self):
        # Catches: flooding the message with every branch, or dropping the rest without saying how many.
        stop, message = self._capture_nudge(({"proof": self.PROOF}, {"proof": self.PROOF}), *range(1, 26))
        self.assertEqual(stop.kind, "merged", stop.detail)
        lines = message.splitlines()
        self.assertEqual(lines[0], "omi-lint found new branches without a `Proof:` line:")
        self.assertEqual(lines[1:21], [f"- a.py:{n}: [unproven-branch] new refusal branch has no Proof line "
                                       "→ prove it, or say in the report why it needs no proof" for n in range(1, 21)])
        self.assertEqual(lines[21], "- and 5 more")
        self.assertEqual(lines[22:], list(self.UNPROVEN[2:]))

    def test_no_proof_line_gets_todays_message_even_with_unproven_branches(self):
        # Catches: a report with no `Proof:` line at all being sent the unproven message instead of today's.
        stop, message = self._capture_nudge(({"proof": ()}, {"proof": self.PROOF}), 4)
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertIn("Your report has no `Proof:` line.", message)
        self.assertNotIn("omi-lint found new branches", message)

    def test_a_nudge_that_never_ran_is_asked_for_again(self):
        # Catches: a resume ending at quota or infra before the engineer ran using up the task's one request.
        for ended in (Stop("OMI-2", "quota", "resting"), Stop("OMI-2", "infra", "down"), InfraError("docker down")):
            with self.subTest(ended=repr(ended)):
                self.tearDown()
                self.setUp()
                with mock.patch.object(run_task_use.fix_round_use, "fix_round", side_effect=[ended]):
                    if isinstance(ended, InfraError):
                        with self.assertRaises(InfraError):
                            self._run({"proof": ()})
                    else:
                        self.assertEqual(self._run({"proof": ()}).kind, ended.kind)
                self.assertNotIn("proof_nudged", RunState(self.sq).load("OMI-2"))
                stop = run_task(self.ports(), self.sq, "OMI-2")
                self.assertEqual(stop.kind, "merged", stop.detail)
                self.assertEqual(self._messages()[-1], self.NUDGE)


ITEM = {"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "risk": "high", "stage": "gate",
        "files": [], "parent": None}


class LintReturns(PipelineBase):
    """Violations go back uncounted before a gate, at most twice for each."""

    def test_each_gate_round_has_its_own_returns(self):
        # Catches: the two returns spent once per task, the third result read by a later round, a return counted.
        bad = lint_payload(violation("lost-tests", "a_test.go"))
        self.fake.engineer_lint_plan = [bad, bad, bad, bad, bad, lint_payload()]
        self.fake.lint_plan = [bad]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual([re.search(r"/runs/OMI-2/([\w-]+)\.md", " ".join(argv)).group(1)
                          for argv in self.fake.harness_argvs()],
                         ["task", "lint-1", "lint-2", "gate-fail-1", "lint-3", "lint-4"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)
        self.assertIn("\nlint returns: 4\n", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_a_result_left_after_the_returns_is_not_returned_after_an_auto_add(self):
        # Catches: the gate run again for an added test file reading the third result, so a third return.
        self.board.call("edit", "OMI-2", "--file", "create:a.go", "--file", "modify:omi-board/scripts/x.py")
        self.fake.engineer_lint_plan = [lint_payload(violation("lost-tests", "a_test.go"))] * 3
        self.fake.lint_plan = [lint_payload(auto_scope=["omi-board/tests/test_x.py"])]
        self.assertEqual(run_task(self.ports(), self.sq, "OMI-2").kind, "merged")
        self.assertEqual(len(self.fake.harness_argvs()), 3)

    def test_no_return_no_summary_line(self):
        self.assertEqual(run_task(self.ports(), self.sq, "OMI-2").kind, "merged")
        self.assertNotIn("lint returns", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))


class RunFolderInMemory(unittest.TestCase):
    """run_task reads and writes the run folder only through `p.runs`: same names, same texts."""

    def setUp(self):
        self.runs = FakeFiles(runs={"OMI-2": {"summary.md": "# OMI-2 summary\n"}})
        self.state = FakeState()
        self.board = FakeBoard(item=dict(ITEM))
        self.p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs)

    def test_retry_line_appended_to_summary(self):
        # Catches: the retry line written anywhere but runs/<KEY>/summary.md, or replacing the summary.
        _log_retry(self.p, "OMI-2", 3)
        _log_retry(self.p, "OMI-2", None)   # no reset: nothing written
        self.assertEqual(self.runs.read("OMI-2", "summary.md"),
                         "# OMI-2 summary\n\nretry: attempts reset by main (was 3)\n")

    def test_nudge_line_appended_when_this_pipeline_nudged(self):
        # Catches: `report nudge` missing from summary.md after a nudge, or written when none happened.
        _log_nudge(self.p, None, "OMI-2", 0)
        self.assertEqual(self.runs.read("OMI-2", "summary.md"), "# OMI-2 summary\n")
        self.state.save("OMI-2", {"report_nudges": 1})
        _log_nudge(self.p, None, "OMI-2", 0)
        self.assertEqual(self.runs.read("OMI-2", "summary.md"), "# OMI-2 summary\n\nreport nudge\n")

    def test_scope_stop_names_the_engineers_ruling_from_report(self):
        # Catches: the scope stop not reading runs/<KEY>/report.md, so main never sees the engineer's reason.
        self.runs.write("OMI-2", "report.md", "Status: DONE\nRulings: Ruling: b.go needed for the wiring\n")
        stop = _scope_stop(self.p, "OMI-2", ["b.go"])
        self.assertEqual(stop.detail, "b.go; engineer's reason: Ruling: b.go needed for the wiring")
        self.assertEqual(_scope_stop(self.p, "OMI-3", ["b.go"]).detail, "b.go; engineer's reason: none")

    def test_stop_parks_only_started_work_at_an_infra_stop(self):
        # Catches: started work (a run-<n>.json in the run folder) not found, so an infra stop is not parked.
        from omi_squad.pipeline.domain.stops import Stop
        _stop(self.p, None, "OMI-2", Stop("OMI-2", "infra", "down"))
        self.assertNotIn(("move_stage", "OMI-2", "waiting"), self.board.calls)
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        _stop(self.p, None, "OMI-2", Stop("OMI-2", "infra", "down"))
        self.assertIn(("move_stage", "OMI-2", "waiting"), self.board.calls)
        self.assertEqual(self.state.load("OMI-2")["stage_before_wait"], "gate")

    def test_quota_stop_saves_the_stage_over_an_older_one_and_does_not_park(self):
        # Catches: the next `run` reading the stage of an older stop, or a quota stop waiting for main.
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        self.board.item["stage"] = "fixing"
        self.state.save("OMI-2", {"stage_before_wait": "review"})
        _stop(self.p, None, "OMI-2", Stop("OMI-2", "quota", "resting"))
        state = self.state.load("OMI-2")
        self.assertEqual((state["last_stop"], state["stage_before_wait"]), ("quota", "fixing"))
        self.assertNotIn(("move_stage", "OMI-2", "waiting"), self.board.calls)

    def test_parked_infra_stop_named_running_resumes_with_run(self):
        # Catches: a parked infra stop naming no way back, so main re-runs the wrong command.
        from omi_squad.pipeline.domain.stops import Stop
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        self.board.item["stage"] = "running"
        stop = _stop(self.p, None, "OMI-2", Stop("OMI-2", "infra", "docker down"))
        self.assertTrue(stop.detail.endswith("; resume with `omi_squad.py run OMI-2`"), stop.detail)
        self.assertIn(("move_stage", "OMI-2", "waiting"), self.board.calls)

    def test_parked_infra_stop_at_fixing_resumes_with_the_round_file(self):
        # Catches: `_stop` naming the latest numbered fix file instead of the state-recorded round file,
        # so an infra stop at a gate-fail round tells main to resend an older message.
        from omi_squad.pipeline.domain.stops import Stop
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        self.runs.write("OMI-2", "fix-99.md", "older\n")
        self.board.item["stage"] = "fixing"
        self.state.save("OMI-2", {"round_file": "gate-fail-1.md"})
        stop = _stop(self.p, None, "OMI-2", Stop("OMI-2", "infra", "docker down"))
        self.assertTrue(stop.detail.endswith(
            "; resume with `omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/gate-fail-1.md`"), stop.detail)
        self.assertEqual(self.state.load("OMI-2")["stage_before_wait"], "fixing")

    def test_unparked_infra_stop_before_any_run_keeps_its_detail(self):
        # Catches: a freed-back-to-ready infra stop telling main a resume it cannot run (nothing started).
        from omi_squad.pipeline.domain.stops import Stop
        stop = _stop(self.p, None, "OMI-2", Stop("OMI-2", "infra", "slot gone"))
        self.assertEqual(stop.detail, "slot gone")

    def test_names_lists_the_run_folder(self):
        # Catches: a numbered message (gate-fail-<n>.md) overwriting an earlier one because names were missed.
        self.runs.write("OMI-2", "gate-fail-1.md", "x")
        self.runs.write("OMI-2", "context/plan/p.md", "x")
        self.assertEqual(_names(self.p, "OMI-2"), {"summary.md", "gate-fail-1.md", "context"})
        self.assertEqual(_names(self.p, "OMI-9"), set())


class GateStart(PipelineBase):
    """`start="gate"` enters the gate loop without a dispatch: a gate failure goes to the engineer."""

    def test_start_gate_failure_goes_to_the_engineer(self):
        # Catches: a manual gate failure stopping for main (or re-dispatching) instead of a counted
        # fix round with the gate log, after which the gate passes and the task merges.
        from omi_squad.agents.use_cases.dispatch import dispatch
        from omi_squad.entry import wiring
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"})
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None)
        self.fake.verify_plan.write_text("1")   # the manual gate fails once
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // fixed\n"})
        stop = run_task(self.ports(), self.sq, "OMI-2", start="gate")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "merged"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)   # the gate-fail round counts
        argv = self.fake.harness_argvs()
        self.assertEqual(len(argv), 2)   # dispatch + the fix resume: no second dispatch
        self.assertIn("--resume", argv[1])
        self.assertTrue(any("gate-fail-1.md" in a for a in argv[1]), argv[1])


class RescueFirst(PipelineBase):
    """An item a killed command left at `running` or `fixing`: `recover` and `fix` rescue its work first."""

    def _ports(self, report=None, rescue_error=None, resumed=Outcome("infra", "stop here")):
        """Real ports; `rescue` records the killed run as the real one does. `self.seen` is the order of calls."""
        self.seen = seen = []
        self.collect_args = []
        test, ports = self, self.ports()

        class Agents:
            def __getattr__(self, name):
                return getattr(ports.agents, name)

            def collect(self, key, finished=False):
                test.collect_args.append(finished)
                return ports.agents.collect(key, finished=finished)

            def rescue(self, key):
                seen.append("rescue")
                if rescue_error:
                    raise rescue_error
                folder = test.fake.runs(key)
                folder.mkdir(parents=True, exist_ok=True)
                run_id = test.board.agent_run_start(key, slot="engineer", account="A", profile="engineer",
                                                    harness="claudecode", model="sonnet", effort="medium")
                (folder / "run-1.json").write_text(json.dumps({"meta": {
                    "profile": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
                    "account": "A", "run_id": run_id, "slot": "engineer", "role": "engineer"},
                    "stdout": "", "timed_out": True}), encoding="utf-8")
                if report:
                    (folder / "report.md").write_text(report, encoding="utf-8")

            def resume(self, key, message_file, profile=None, prefer=None):
                seen.append(message_file)
                return resumed
        return dataclasses.replace(ports, agents=Agents())

    def _run(self, ports, **opts):
        def gate(p, sq, key):
            self.seen.append("gate")
            return False, "", [], Stop(key, "uncollected", "gate reached")
        with mock.patch.object(run_task_use, "gate", gate):
            return run_task(ports, self.sq, "OMI-2", **opts)

    def test_recover_with_a_blocked_report_stops_blocked(self):
        self.board.move_stage("OMI-2", "running")
        stop = self._run(self._ports("Status: BLOCKED\nRulings: none\nQuestion: which?\n"), start="recover")
        self.assertEqual((stop.kind, stop.detail, self.seen), ("blocked", "which?", ["rescue"]))

    def test_recover_without_a_report_resumes_the_engineer_uncounted(self):
        # Catches: a killed run stopping as infra for main, or its resume spending an attempt.
        self.board.move_stage("OMI-2", "running")
        stop = self._run(self._ports(resumed=Outcome("ok", "")), start="recover")
        self.assertEqual((stop.kind, self.seen), ("uncollected", ["rescue", "/runs/OMI-2/report-nudge.md", "gate"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)

    def test_recover_after_a_failed_run_with_a_done_report_runs_no_engineer(self):
        # Catches: a recovered failed run with a valid DONE report asking the engineer to write it again
        # instead of going on to the gate.
        self.board.move_stage("OMI-2", "running")
        stop = self._run(self._ports("Status: DONE\nRulings: none\n"), start="recover")
        self.assertEqual((stop.kind, self.seen, self.collect_args), ("uncollected", ["rescue", "gate"], [True]))

    def test_recover_after_a_failed_run_without_a_report_asks_for_it(self):
        # Catches: a recovered failed run with no valid report stopping as infra for main instead of
        # resuming the engineer once, uncounted, to write it; a second infra failure stops as infra.
        self.board.move_stage("OMI-2", "running")
        stop = self._run(self._ports(resumed=Outcome("infra", "stop here")), start="recover")
        self.assertEqual((stop.kind, stop.detail, self.seen, self.collect_args),
                         ("infra", "stop here; resume with `omi_squad.py gate OMI-2`",
                          ["rescue", "/runs/OMI-2/report-nudge.md"], [True]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)   # the resume is not an attempt

    def test_run_with_a_profile_resumes_a_killed_run_on_it(self):
        # Catches: `run --profile P` on a killed command's item dropping P, so the last profile resumes (F-223).
        for killed, outcomes in (("no_report", ["infra"]), ("cut_off", ["no_report", "infra"])):
            with self.subTest(killed=killed):
                self.board.move_stage("OMI-2", "running")
                want, profiles, ports = ["eng-b"] * len(outcomes), [], self._ports()
                ports.agents.resume = lambda key, message_file, profile=None, prefer=None: \
                    profiles.append(profile) or Outcome(outcomes.pop(0), "x")
                with mock.patch.object(run_task_use, "_collect_killed", return_value=Stop("OMI-2", killed, "x")):
                    self._run(ports, profile="eng-b")
                self.assertEqual(profiles, want)

    def test_proof_nudge_of_a_recovered_run_is_on_the_given_profile(self):
        # Catches: `run --profile P` on a killed run with a DONE report without proof resuming on the last profile.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        for resumed, want in (("ok", ["eng-b"]), ("no_report", ["eng-b", "eng-b"])):
            with self.subTest(resumed=resumed):
                state = RunState(self.sq).load("OMI-2")
                state.pop("proof_nudged", None)
                RunState(self.sq).save("OMI-2", state)
                self.board.move_stage("OMI-2", "running")
                profiles, outcomes = [], [resumed, "ok"]
                ports = self._ports("Status: DONE\nRulings: none\n")
                ports.agents.resume = lambda key, message_file, profile=None, prefer=None: \
                    profiles.append(profile) or Outcome(outcomes.pop(0), "")
                self._run(ports, profile="eng-b")
                self.assertEqual(profiles, want)

    def test_dispatch_of_an_interrupted_item_recovers_it(self):
        # Catches: `run` on a killed command's item dispatching again, its branch reset dropping the unpushed commits.
        for stage in ("running", "fixing"):
            with self.subTest(stage=stage):
                self.board.move_stage("OMI-2", stage)
                stop = self._run(self._ports("Status: DONE\nRulings: none\n"))
                self.assertEqual((stop.kind, self.seen), ("uncollected", ["rescue", "gate"]))
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_fix_rescues_an_interrupted_item_first(self):
        # Catches: the fix round's branch reset dropping the commits of the killed run.
        for stage in ("running", "fixing"):
            with self.subTest(stage=stage):
                self.board.move_stage("OMI-2", stage)
                self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
                self.assertEqual(self.seen, ["rescue", "/runs/OMI-2/fix-1.md"])

    def test_fix_after_a_killed_counted_round_is_not_counted_again(self):
        # Catches: one killed round costing two attempts, so its rerun stops at max_attempts and never runs.
        for stage in ("running", "fixing"):
            with self.subTest(stage=stage):
                state = RunState(self.sq).load("OMI-2")
                state.update(attempts=self.sq.max_attempts, last_stop="findings")   # the killed round paid the last one
                RunState(self.sq).save("OMI-2", state)
                self.board.move_stage("OMI-2", stage)
                stop = self._run(self._ports(resumed=Outcome("ok", "")), start="fix",
                                 message_file="/runs/OMI-2/fix-1.md")
                self.assertEqual((stop.kind, self.seen), ("uncollected", ["rescue", "/runs/OMI-2/fix-1.md", "gate"]))
                self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_fix_of_a_waiting_item_does_not_rescue(self):
        self.board.move_stage("OMI-2", "waiting")
        self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.seen, ["/runs/OMI-2/fix-1.md"])

    def _parked_infra_round(self, counted, attempts, file="fix-1.md", text="try again\n"):
        """OMI-2 waiting, parked at infra by the round saved in state (round_file/round_counted)."""
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / file).write_text(text, encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=attempts, last_stop="infra",
                     round_file=file, round_counted=counted)
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")

    def test_free_answer_rerun_after_infra_costs_no_attempt(self):
        # Catches (fix-1 1a): an answer to needs_decision parked at infra, rerun with its named fix command
        # at the attempt limit, spending an attempt or hitting max_attempts so the engineer never runs.
        self._parked_infra_round(False, self.sq.max_attempts, text="use orders\n")
        stop = self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("infra", ["/runs/OMI-2/fix-1.md"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_counted_rerun_after_killed_round_costs_no_second_attempt(self):
        # Catches (fix-2 2): a counted round at fixing with attempts at the limit; its fix hits infra,
        # uncounted, and the next fix from that state runs the engineer costing nothing more.
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=self.sq.max_attempts, round_file="fix-1.md", round_counted=True)
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "fixing")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        stop = self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("infra", ["rescue", "/runs/OMI-2/fix-1.md"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)
        # The infra stop parked it at waiting; fix again from that state: the engineer runs (saved
        # count of the rescued round is free) and attempts stay at the limit.
        self.seen = []
        stop = self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("infra", ["/runs/OMI-2/fix-1.md"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_saved_count_is_used_only_for_an_infra_stop(self):
        # Catches (fix-1 proof): a rerun whose last stop is not infra taking the parked round's saved
        # count, so a free answer rerun after findings spends no attempt.
        self._parked_infra_round(False, self.sq.max_attempts - 1, text="use orders\n")
        state = RunState(self.sq).load("OMI-2")
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-2", state)
        stop = self._run(self._ports(resumed=Outcome("ok", "")), start="fix",
                         message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("uncollected", ["/runs/OMI-2/fix-1.md", "gate"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_saved_count_is_used_only_for_the_parked_file(self):
        # Catches (fix-1 proof): a rerun with a different message than the parked round taking the saved
        # count, so its own round is free.
        self._parked_infra_round(False, self.sq.max_attempts - 1)
        (self.fake.runs("OMI-2") / "fix-2.md").write_text("again\n", encoding="utf-8")
        stop = self._run(self._ports(resumed=Outcome("ok", "")), start="fix",
                         message_file="/runs/OMI-2/fix-2.md")
        self.assertEqual((stop.kind, self.seen), ("uncollected", ["/runs/OMI-2/fix-2.md", "gate"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_counted_round_refunded_by_infra_is_counted_once_when_it_succeeds(self):
        # Catches (fix-1 1c): a counted round that hit infra and was refunded, whose named fix command
        # succeeds without counting it, so the round the engineer did run costs nothing.
        self._parked_infra_round(True, self.sq.max_attempts - 1)
        stop = self._run(self._ports(resumed=Outcome("ok", "")), start="fix",
                         message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("uncollected", ["/runs/OMI-2/fix-1.md", "gate"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_counted_infra_round_charged_once_then_killed_then_rerun_free(self):
        # Catches (fix-2 1): counted fix-1.md hits infra and is refunded; its named command charges the
        # attempt and is killed at fixing; the next fix runs the engineer and costs nothing more.
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=self.sq.max_attempts - 1, last_stop="findings")
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        # 1. counted fix-1.md hits infra: charged, then refunded (round_file/round_counted saved).
        stop = self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("infra", ["/runs/OMI-2/fix-1.md"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts - 1)
        # 2. its named command charges the attempt once, then the command is killed at fixing: the
        #    charge stays (no outcome, no refund), stage fixing, last_stop still infra from step 1.
        self._parked_infra_round(True, self.sq.max_attempts)
        self.board.move_stage("OMI-2", "fixing")
        # 3. the next fix rescues first, runs the engineer and costs nothing more, at the limit.
        self.seen = []
        stop = self._run(self._ports(), start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, self.seen), ("infra", ["rescue", "/runs/OMI-2/fix-1.md"]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_a_failed_rescue_leaves_the_item_where_the_next_command_rescues_it(self):
        # Catches: the item parked at `waiting` after a failed rescue, where `gate` and `fix` no longer rescue, so
        # the next one drops the commits.
        for start in ("recover", "fix"):
            with self.subTest(start=start):
                self.board.move_stage("OMI-2", "running")
                self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
                (self.fake.runs("OMI-2") / "run-1.json").write_text("{}", encoding="utf-8")
                stop = self._run(self._ports(rescue_error=InfraError("docker down")), start=start,
                                 message_file="/runs/OMI-2/fix-1.md")
                self.assertEqual((stop.kind, stop.detail, self.seen), ("infra", "docker down", ["rescue"]))
                self.assertEqual(self.board.show("OMI-2")["stage"], "running")

    def test_a_failed_rescue_at_waiting_names_the_resume_command_and_keeps_the_stage_before_wait(self):
        # Catches: the infra stop of a failed rescue for an item already parked at `waiting` carrying no
        # resume command, so main cannot tell how to retry it, or the stage recorded before the wait
        # rewritten to `waiting`.
        state = RunState(self.sq).load("OMI-2")
        state["stage_before_wait"] = "fixing"
        state["round_file"] = "gate-fail-1.md"
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "run-1.json").write_text("{}", encoding="utf-8")
        stop = self._run(self._ports(rescue_error=InfraError("docker down")), start="recover")
        self.assertEqual((stop.kind, self.seen), ("infra", ["rescue"]))
        self.assertTrue(stop.detail.endswith(
            "; resume with `omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/gate-fail-1.md`"), stop.detail)
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertEqual(RunState(self.sq).load("OMI-2")["stage_before_wait"], "fixing")

    def test_a_failed_rescue_at_fixing_stays_unparked(self):
        # Catches: a failed rescue parking the item at `waiting`, where `gate` and `fix` no longer rescue
        # it, so the next command drops the unpushed commits. Compare the bare stop at `running` above.
        self.board.move_stage("OMI-2", "fixing")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "run-1.json").write_text("{}", encoding="utf-8")
        stop = self._run(self._ports(rescue_error=InfraError("docker down")), start="fix",
                         message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, stop.detail, self.seen), ("infra", "docker down", ["rescue"]))
        self.assertEqual(self.board.show("OMI-2")["stage"], "fixing")

    def test_a_lock_conflict_leaves_the_item_where_the_next_command_rescues_it(self):
        self.board.call("add", "task", "Other", "--repo", "sandbox/api")
        other = self.board.call("list", "--kind", "task")[-1]["key"]
        self.board.call("edit", other, "--file", "modify:a.go")
        self.board.call("lock", other)
        self.board.move_stage("OMI-2", "running")
        stop = self._run(self._ports(), start="recover")
        self.assertEqual((stop.kind, self.seen), ("locked", []))
        self.assertIn("rerun `gate OMI-2` after", stop.detail)
        self.assertEqual(self.board.show("OMI-2")["stage"], "running")


class AfterQuota(PipelineBase):
    """`run` after a `quota` stop goes on where it was: the options the stage's own start gets."""

    def _quota_state(self, stage, **extra):
        folder = self.fake.runs("OMI-2")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.md").write_text("Status: DONE\nRulings: none\nProof: none (scripted)\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(last_stop="quota", stage_before_wait=stage, **extra)
        RunState(self.sq).save("OMI-2", state)

    def _run(self, resumed=Outcome("infra", "stop here"), gates=(), **opts):
        """(stop, the engineer's rounds as (file, profile), the `last_stop` the gate or the first round saw).
        `gates`: whether each gate passes; after them it stops as `uncollected`."""
        rounds, saved, gates = [], [], list(gates)
        ports = self.ports()

        class Agents:
            def __getattr__(self, name):
                return getattr(ports.agents, name)

            def dispatch(self, *_args):
                raise AssertionError("dispatched from the start")

            def resume(self, key, message_file, profile=None, prefer=None):
                saved.append(ports.state.load(key)["last_stop"])
                rounds.append((message_file, profile))
                return resumed

        def gate(p, sq, key):
            saved.append(p.state.load(key)["last_stop"])
            if gates:
                return gates.pop(0), "the gate failed", [], None
            return False, "", [], Stop(key, "uncollected", "gate reached")
        with mock.patch.object(run_task_use, "gate", gate):
            stop = run_task(dataclasses.replace(ports, agents=Agents()), self.sq, "OMI-2", **opts)
        return stop, rounds, saved[0]

    def test_gate_start_locks_and_forgets_the_quota_stop(self):
        # Catches: the next `run` after a crash here still read as one after a usage limit.
        self._quota_state("review")
        stop, rounds, saved = self._run()
        self.assertEqual((stop.detail, rounds, saved), ("gate reached", [], None))
        self.assertEqual({row["key"] for row in self.board.call("locks")}, {"OMI-2"})

    def test_a_quota_stop_at_the_review_sends_no_engineer_for_a_proof(self):
        # Catches: the run that goes on at the gate after a quota stop at the review resuming the engineer
        # to ask for a proof or a lint return, though the gate has passed already and none may run.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self._quota_state("review")
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")
        reached = Stop("OMI-2", "findings", "runs/OMI-2/review.md")
        with mock.patch.object(run_task_use, "review", return_value=reached):
            stop, rounds, _ = self._run(resumed=Outcome("infra", "stop here"), gates=[True])
        self.assertEqual((stop.kind, stop.detail), ("findings", "runs/OMI-2/review.md"))
        self.assertEqual(rounds, [])   # gate, then review: no engineer run added

    def test_a_quota_stop_at_the_review_sends_a_failed_gate_to_the_engineer(self):
        # The gate on that way fails: its fix round goes to the engineer as always.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self._quota_state("review")
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")
        stop, rounds, _ = self._run(gates=[False])
        self.assertEqual((stop.kind, rounds), ("infra", [("/runs/OMI-2/gate-fail-1.md", None)]))

    def test_undone_report_starts_over(self):
        # Catches: unfinished work sent to the gate.
        self._quota_state("gate")
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: BLOCKED\nRulings: none\n", encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "dispatched from the start"):
            self._run()

    def test_fix_round_is_counted_as_it_was(self):
        # Catches: an uncounted round (an answer, a nudge) costing an attempt when it is given again, or a counted
        # one going free.
        for counted in (True, False):
            with self.subTest(counted=counted):
                self._quota_state("fixing", round_file="fix-1.md", round_counted=counted, attempts=0)
                (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
                stop, rounds, saved = self._run(resumed=Outcome("ok", ""))
                self.assertEqual((stop.detail, rounds, saved), ("gate reached", [("/runs/OMI-2/fix-1.md", None)], None))
                self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], int(counted))

    def test_named_profile_runs_the_round_given_again(self):
        # Catches: `run --profile` ignored in the round given again.
        self._quota_state("fixing", round_file="fix-1.md", round_counted=False)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        _, rounds, _ = self._run(profile="engineer")
        self.assertEqual(rounds, [("/runs/OMI-2/fix-1.md", "engineer")])

    def test_fix_round_with_its_file_gone_starts_over(self):
        # Catches: the next `run` resuming the engineer on a missing fix message that names the file.
        self._quota_state("fixing", round_file="fix-1.md", round_counted=True, attempts=0)
        seen = []
        ports = self.ports()

        class Agents:
            def __getattr__(self, name):
                return getattr(ports.agents, name)

            def dispatch(self, key, profile, model, effort):
                seen.append(("dispatch", key))
                return Outcome("infra", "stop here")

            def resume(self, key, message_file, profile=None, prefer=None):
                seen.append(("resume", message_file))
                return Outcome("infra", "resumed")

        stop = run_task(dataclasses.replace(ports, agents=Agents()), self.sq, "OMI-2")
        self.assertEqual(seen, [("dispatch", "OMI-2")])
        self.assertEqual((stop.kind, stop.detail), ("infra", "stop here"))

    def test_named_profile_is_forced_on_the_first_round_after_the_gate_only(self):
        # Catches: `run --profile` ignored when the run goes on at the gate, or forced on every later round, so a
        # limit of that profile stops the task instead of moving it.
        self._quota_state("gate")
        _, rounds, _ = self._run(resumed=Outcome("ok", ""), gates=[False, False], profile="engineer")
        self.assertEqual(rounds, [("/runs/OMI-2/gate-fail-1.md", "engineer"), ("/runs/OMI-2/gate-fail-2.md", None)])

    def test_named_profile_runs_the_first_conflict_round_only(self):
        # Catches: the same in the rounds the merge sends back.
        self._quota_state("gate")
        conflict = {"kind": "conflict", "detail": "a.go conflicts"}
        with mock.patch.object(run_task_use.merge, "_merge", return_value=conflict):
            _, rounds, _ = self._run(resumed=Outcome("ok", ""), gates=[True, True], profile="engineer")
        self.assertEqual(rounds, [("/runs/OMI-2/conflict-1.md", "engineer"), ("/runs/OMI-2/conflict-2.md", None)])

    def test_named_profile_runs_the_proof_request(self):
        # Catches: the engineer asked for its missing proof on another profile than the named one.
        self.board.call("edit", "OMI-2", "--risk", "medium")
        self._quota_state("gate")
        (self.fake.runs("OMI-2") / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")
        _, rounds, _ = self._run(resumed=Outcome("ok", ""), profile="engineer")
        self.assertEqual(rounds, [("/runs/OMI-2/proof-nudge.md", "engineer")])

    def test_a_killed_run_is_still_recovered(self):
        # Catches: an old quota stop winning over the rescue of work a killed command left unpushed.
        self._quota_state("gate")
        self.board.move_stage("OMI-2", "running")
        with mock.patch.object(run_task_use, "_collect_killed",
                               return_value=Stop("OMI-2", "blocked", "recovered")):
            ports = self.ports()
            agents = mock.Mock(wraps=ports.agents)
            agents.rescue = mock.Mock()
            stop = run_task(dataclasses.replace(ports, agents=agents), self.sq, "OMI-2")
        agents.rescue.assert_called_once_with("OMI-2")
        self.assertEqual(stop.detail, "recovered")


class OutsideTestOrDocAdds(PipelineBase):
    """A test/doc file outside Files of a listed plugin is added to the task and the gate goes on;
    code outside Files still stops at scope (OMI-313)."""

    def _list_plugin_file(self):
        # OMI-2's Files (a.go, shared.go) gain one omi-board code file, so omi-board is a listed plugin.
        self.board.call("edit", "OMI-2", "--file", "create:a.go", "--file", "modify:shared.go",
                        "--file", "modify:omi-board/scripts/x.py")

    def test_outside_test_file_is_added_and_the_gate_goes_on(self):
        # Catches: a test file outside Files stopping the task for main instead of being added.
        self._list_plugin_file()
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/tests/test_x.py": "def test_x():\n    assert True\n"})
        self.fake.lint_plan = [lint_payload(auto_scope=["omi-board/tests/test_x.py"])]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "merged"))
        self.assertIn("omi-board/tests/test_x.py",
                      [f["path"] for f in self.board.show("OMI-2")["files"]])
        events = self.board.call("history", "OMI-2")
        self.assertTrue(any("outside Files, auto-added: test or doc" in (e.get("new") or "") for e in events),
                        events)

    def test_auto_added_file_is_locked(self):
        # Catches: a test file auto-added to the task staying unlocked, so a second task editing the same test
        # runs in parallel on one file.
        self._list_plugin_file()
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/tests/test_x.py": "def test_x():\n    assert True\n"})
        self.fake.lint_plan = [lint_payload(auto_scope=["omi-board/tests/test_x.py"])]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "merged"))
        # the lock was taken after the auto-add, so the merge's cleanup released it
        events = self.board.call("history", "OMI-2")
        self.assertTrue(any(e.get("field") == "lock" and "omi-board/tests/test_x.py" in (e.get("new") or "")
                            for e in events), events)

    def test_auto_added_path_lock_conflict_is_locked(self):
        # Catches: an auto-added file held by another item crashing the pipeline or staying added unlocked;
        # it must stop at locked naming the path and its holder, rerunning `gate` because the engineer
        # already had the message (in-loop, after the fix resume; not the refused `fix` command).
        self._list_plugin_file()
        self.board.call("add", "task", "Other", "--repo", "sandbox/api")
        other = self.board.call("list", "--kind", "task")[-1]["key"]
        self.board.call("edit", other, "--file", "modify:omi-board/tests/test_x.py")
        self.board.call("lock", other)
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/tests/test_x.py": "def test_x():\n    assert True\n"})
        (self.fake.runs("OMI-2") / "fix-2.md").parent.mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-2.md").write_text("answer\n", encoding="utf-8")
        self.fake.lint_plan = [lint_payload(auto_scope=["omi-board/tests/test_x.py"])]
        stop = run_task(self.ports(), self.sq, "OMI-2", start="fix", message_file="/runs/OMI-2/fix-2.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "locked"))
        self.assertIn("omi-board/tests/test_x.py", stop.detail)
        self.assertIn("rerun `gate OMI-2` after", stop.detail)   # the engineer already had the message
        self.assertNotIn("rerun `fix OMI-2", stop.detail)

    def _held_other_item(self):
        self.board.call("add", "task", "Other", "--repo", "sandbox/api")
        other = self.board.call("list", "--kind", "task")[-1]["key"]
        self.board.call("edit", other, "--file", "modify:omi-board/tests/test_x.py")
        self.board.call("lock", other)
        return other

    def test_gate_start_with_held_path_stops_locked(self):
        # Catches: a re-gated task (start="gate") skipping the lock, so a path another item holds is never refused.
        self._list_plugin_file()
        self._held_other_item()
        self.board.call("edit", "OMI-2", "--file", "modify:omi-board/tests/test_x.py")
        stop = run_task(self.ports(), self.sq, "OMI-2", start="gate")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "locked"))
        self.assertIn("omi-board/tests/test_x.py", stop.detail)
        self.assertNotIn("engineer's reason", stop.detail)
        self.assertNotEqual(self.board.show("OMI-2")["stage"], "done")

    def test_gate_lock_conflict_is_locked_not_scope(self):
        # Catches: a lock conflict reported as scope, so main is asked for an engineer's reason that is no one's.
        self._list_plugin_file()
        other = self._held_other_item()
        self.board.call("edit", "OMI-2", "--file", "modify:omi-board/tests/test_x.py")
        stop = run_task(self.ports(), self.sq, "OMI-2", start="gate")
        self.assertEqual(stop.kind, "locked")
        self.assertIn(f"({other})", stop.detail)
        self.assertNotIn("engineer's reason", stop.detail)

    def test_fix_lock_conflict_names_the_fix_command(self):
        # Catches: a lock conflict at start="fix" telling main to run `gate`, which drops the fix message.
        self._list_plugin_file()
        self._held_other_item()
        self.board.call("edit", "OMI-2", "--file", "modify:omi-board/tests/test_x.py")
        stop = run_task(self.ports(), self.sq, "OMI-2", start="fix", message_file="/runs/OMI-2/fix-2.md", profile="p2")
        self.assertEqual(stop.kind, "locked")
        self.assertIn(f"rerun `fix OMI-2 {runs_dir(self.sq, 'OMI-2') / 'fix-2.md'} --profile p2` after", stop.detail)

    def test_fix_after_locked_is_not_counted(self):
        # Catches: the answer resent after a lock conflict counting as a failed fix round.
        state = RunState(self.sq)
        saved = state.load("OMI-2")
        saved.update(attempts=1, last_stop="locked")
        state.save("OMI-2", saved)
        message = self.sq.root / "fix-2.md"
        message.write_text("answer\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n"})
        run_task(self.ports(), self.sq, "OMI-2", start="fix", message_file=str(message))
        self.assertEqual(state.load("OMI-2")["attempts"], 1)

    def test_fix_start_with_held_path_stops_locked_before_engineer(self):
        # Catches: start="fix" running the engineer before the lock check on a path another item holds.
        self._list_plugin_file()
        self._held_other_item()
        self.board.call("edit", "OMI-2", "--file", "modify:omi-board/tests/test_x.py")
        stop = run_task(self.ports(), self.sq, "OMI-2", start="fix")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "locked"))
        self.assertIn("omi-board/tests/test_x.py", stop.detail)
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_outside_code_file_still_stops_scope(self):
        # Catches: a code file outside Files being auto-added like a test/doc file.
        self._list_plugin_file()
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/scripts/evil.py": "x = 1\n"})
        self.fake.lint_plan = [lint_payload(violation("scope", "omi-board/scripts/evil.py"))]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "scope"))
        self.assertIn("omi-board/scripts/evil.py", stop.detail)
        self.assertNotIn("omi-board/scripts/evil.py",
                         [f["path"] for f in self.board.show("OMI-2")["files"]])

    def test_outside_nested_docs_code_file_still_stops_scope(self):
        # Catches: only the first segment is the plugin prefix — code under a nested docs/ folder of a
        # listed plugin (`omi-board/scripts/omi_board/docs/x.py`) is not auto-added.
        self._list_plugin_file()
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/scripts/omi_board/docs/x.py": "x = 1\n"})
        self.fake.lint_plan = [lint_payload(violation("scope", "omi-board/scripts/omi_board/docs/x.py"))]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "scope"))
        self.assertIn("omi-board/scripts/omi_board/docs/x.py", stop.detail)
        self.assertNotIn("omi-board/scripts/omi_board/docs/x.py",
                         [f["path"] for f in self.board.show("OMI-2")["files"]])

    def test_outside_nested_template_test_file_still_stops_scope(self):
        # Catches: a shipped template's test file (`.../templates/python/tests/conftest.py`) being
        # auto-added because an ancestor prefix is treated as a plugin root.
        self.board.call("edit", "OMI-2", "--file", "create:a.go", "--file", "modify:shared.go",
                        "--file", "modify:omi-skills/templates/python/pyproject.toml")
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-skills/templates/python/tests/conftest.py": "x = 1\n"})
        self.fake.lint_plan = [lint_payload(violation("scope", "omi-skills/templates/python/tests/conftest.py"))]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "scope"))
        self.assertIn("omi-skills/templates/python/tests/conftest.py", stop.detail)

    def test_mixed_outside_adds_tests_and_stops_on_code(self):
        # Catches: a mixed outside set either stopping whole (test file not added) or naming the test file in the stop.
        self._list_plugin_file()
        self.fake.agent = self.fake.agent_writes(
            {"a.go": "x\n", "omi-board/tests/test_x.py": "def test_x():\n    assert True\n",
             "omi-board/scripts/evil.py": "x = 1\n"})
        self.fake.lint_plan = [lint_payload(violation("scope", "omi-board/scripts/evil.py"),
                                            auto_scope=["omi-board/tests/test_x.py"])]
        stop = run_task(self.ports(), self.sq, "OMI-2")
        self.assertEqual((stop.key, stop.kind), ("OMI-2", "scope"))
        self.assertIn("omi-board/scripts/evil.py", stop.detail)
        self.assertNotIn("omi-board/tests/test_x.py", stop.detail)
        paths = [f["path"] for f in self.board.show("OMI-2")["files"]]
        self.assertIn("omi-board/tests/test_x.py", paths)
        self.assertNotIn("omi-board/scripts/evil.py", paths)


class NitOnlyReview(PipelineBase):
    """A nit-only review merges and its lines become board findings; any other severity still stops.
    OMI-3 is the high-risk task of the fixture plan, so it is reviewed; OMI-2 (low) is not."""

    def test_nit_only_review_merges_and_records_findings(self):
        # Catches: a nit-only review stopping at findings instead of merging, or its lines not recorded.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: comment style")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "merged"))
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual([(f["severity"], f["text"]) for f in open_], [("nit", "comment style")])
        self.assertTrue(open_[0]["key"].startswith("F-"))
        self.assertIn("review: 1 nit(s) recorded as findings",
                      (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))

    def test_nit_kept_verbatim_with_outside_files_marker(self):
        # Catches: the outside Files marker dropped from the recorded finding's text.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("b.go:L2: nit: outside Files: b.go rename")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "merged"))
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual(len(open_), 1)
        self.assertEqual(open_[0]["severity"], "nit")
        self.assertIn("outside Files: b.go", open_[0]["text"])

    def test_risk_with_nit_still_stops(self):
        # Catches: a risk line riding through with a nit, instead of stopping at findings with nothing recorded.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: risk: unchecked\nb.go:L2: nit: tidy")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "findings"))
        self.assertEqual(self.board.finding("list", "--item", "OMI-3", "--status", "open"), [])
        self.assertNotIn("nit(s) recorded", (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))

    def test_fileless_nit_stops_and_records_nothing(self):
        # Catches: a file-less nit line reaching `finding add --from` (which refuses it without --file)
        # instead of stopping at findings like a risk, with nothing recorded and no exception.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: tidy\nL12: nit: no file")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "findings"))
        self.assertEqual(self.board.finding("list", "--item", "OMI-3", "--status", "open"), [])
        self.assertNotIn("nit(s) recorded", (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))

    def test_repeated_nit_recorded_once(self):
        # Catches: the same nit line on two reviews of one item recorded twice.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: comment style")
        first = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((first.key, first.kind), ("OMI-3", "merged"))
        # A second review of the same item repeating the same nit line: still one finding.
        # Clear the stamp the merge left, or review() skips the unchanged patch without a reviewer.
        state = RunState(self.sq).load("OMI-3"); state["reviewed_patch_id"] = None
        RunState(self.sq).save("OMI-3", state)
        self.assertIsNone(review(self.ports(), self.sq, "OMI-3"))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 2)
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual([(f["severity"], f["text"]) for f in open_], [("nit", "comment style")])


class OutsideFilesReview(PipelineBase):
    """A finding marked `outside Files:` is recorded like a nit and never stops, even a bug (OMI-283)."""

    def test_outside_files_bug_is_recorded_and_merges(self):
        # Catches: a bug outside Files stopping at findings for work the engineer may not do,
        # or the merged stop not naming the recorded finding for main to plan.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: bug: x outside Files: b.go")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "merged"))
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual(len(open_), 1)
        self.assertEqual(open_[0]["severity"], "bug")
        self.assertIn("x outside Files: b.go", open_[0]["text"])
        self.assertIn(open_[0]["key"], stop.detail)
        self.assertIn("outside-Files finding(s) recorded", stop.detail)
        self.assertIn("review: 1 finding(s) recorded on the board (1 outside Files)",
                      (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))

    def test_outside_files_repeated_is_recorded_once(self):
        # Catches: a later review repeating the same outside-Files line recording a second finding.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: bug: x outside Files: b.go")
        first = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((first.key, first.kind), ("OMI-3", "merged"))
        # Clear the stamp the merge left, or review() skips the unchanged patch without a reviewer.
        state = RunState(self.sq).load("OMI-3"); state["reviewed_patch_id"] = None
        RunState(self.sq).save("OMI-3", state)
        self.assertIsNone(review(self.ports(), self.sq, "OMI-3"))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 2)
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual(len(open_), 1)
        self.assertEqual(RunState(self.sq).load("OMI-3")["outside_recorded"], [open_[0]["key"]])

    def test_empty_text_nit_before_outside_bug_does_not_misfile(self):
        # Catches: an empty-text nit (stripped to 'a.go:L1: nit:') the board skips shifting the
        # prefix-wise key mapping, so the outside bug's F-n is filed under the nit and never named.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(
            "a.go:L1: nit: \nb.go:L2: bug: y outside Files: c.go")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "merged"))
        open_ = self.board.finding("list", "--item", "OMI-3", "--status", "open")
        self.assertEqual([(f["severity"], f["text"]) for f in open_],
                         [("bug", "y outside Files: c.go")])
        self.assertEqual(RunState(self.sq).load("OMI-3")["outside_recorded"], [open_[0]["key"]])
        self.assertIn(open_[0]["key"], stop.detail)
        # A second review repeating the empty nit does not re-record the bug as a duplicate.
        # Clear the stamp the merge left, or review() skips the unchanged patch without a reviewer.
        state = RunState(self.sq).load("OMI-3"); state["reviewed_patch_id"] = None
        RunState(self.sq).save("OMI-3", state)
        self.assertIsNone(review(self.ports(), self.sq, "OMI-3"))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 2)
        self.assertEqual(len(self.board.finding("list", "--item", "OMI-3", "--status", "open")), 1)

    def test_empty_text_risk_still_stops(self):
        # Catches: an empty-text risk dropped by the recording filter before the stop checks, so
        # the task merges with the risk unreported (its explanation sits in a paragraph below).
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: risk: \n\nThe explanation follows.")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "findings"))
        self.assertEqual(self.board.finding("list", "--item", "OMI-3", "--status", "open"), [])

    def test_bug_inside_files_still_stops(self):
        # Catches: a bug with no outside Files marker riding through like an outside one.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: bug: x")
        stop = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((stop.key, stop.kind), ("OMI-3", "findings"))
        self.assertEqual(self.board.finding("list", "--item", "OMI-3", "--status", "open"), [])


class UnchangedPatch(PipelineBase):
    """An unchanged patch keeps its review verdict; a fixed patch is reviewed again (OMI-274 Task 4)."""

    def test_rebased_unchanged_patch_skips_re_review(self):
        # Catches: a re-gated unchanged patch (develop moved with an unrelated file, as a merge
        # rebase would) running a second reviewer round instead of keeping the passed verdict.
        from omi_squad.agents.use_cases.dispatch import dispatch
        from omi_squad.entry import wiring
        from omi_squad.pipeline.use_cases.gate import gate
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-3", None, None, None)
        ok, text, _, _ = gate(self.ports(), self.sq, "OMI-3")
        self.assertTrue(ok, text)
        self.assertIsNone(review(self.ports(), self.sq, "OMI-3"))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        reviewed_sha = RunState(self.sq).load("OMI-3")["reviewed_sha"]
        self.assertTrue(reviewed_sha)
        gated = RunState(self.sq).load("OMI-3")["gated_patch_id"]
        self.assertTrue(gated)
        self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})
        ok, text, _, _ = gate(self.ports(), self.sq, "OMI-3")
        self.assertTrue(ok, text)
        self.assertEqual(RunState(self.sq).load("OMI-3")["gated_patch_id"], gated)
        self.assertIsNone(review(self.ports(), self.sq, "OMI-3"))
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        self.assertIn("review: skipped, patch unchanged since the last passed review",
                      (self.fake.runs("OMI-3") / "summary.md").read_text(encoding="utf-8"))
        # Catches: a skipped review moving reviewed_sha to the rebased gated head, so that commit
        # (on no branch after the rebase) becomes the diff base a later re-review cannot resolve.
        self.assertEqual(RunState(self.sq).load("OMI-3")["reviewed_sha"], reviewed_sha)

    def test_fixed_patch_is_reviewed_again(self):
        # Catches: a review after the engineer fixed findings being skipped as unchanged.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error", "No findings.")
        first = run_task(self.ports(), self.sq, "OMI-3")
        self.assertEqual((first.key, first.kind), ("OMI-3", "findings"))
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // fixed\n"})
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("fix it\n", encoding="utf-8")
        from omi_squad.pipeline.use_cases.run import run
        stop = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stop), [("OMI-3", "merged")])
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 2)


class NitRecordingGating(unittest.TestCase):
    """nits_recorded grows only by the lines `finding add` actually returned keys for (in-memory review)."""

    def setUp(self):
        self.runs = FakeFiles(runs={"OMI-2": {"summary.md": ""}})
        self.state = FakeState({"OMI-2": {"gated_sha": "g1", "nits_recorded": []}})
        self.sq = SimpleNamespace(base_branch="develop", constraints=None)
        self.item = {"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "risk": "high",
                     "stage": "gate", "files": [], "parent": None}

    def ports(self, review_text, added):
        class Board(FakeBoard):
            def finding(self, action, *args):
                self.calls.append(("finding", action, args))
                if action == "add":
                    return {"keys": added}
                return {}

        self.agents = ReviewAgents(self.runs, review_text)
        return pipeline_fake_ports(board=Board(item=dict(self.item)), state=self.state, runs=self.runs,
                                   agents=self.agents)

    def test_recorded_extends_only_with_returned_keys(self):
        # Catches: a line marked recorded without a board finding behind it, so a later review never retries it.
        review_text = "a.go:L1: nit: one\nb.go:L2: nit: two\n"
        self.assertIsNone(review(self.ports(review_text, ["F-1"]), self.sq, "OMI-2"))
        self.assertEqual(self.state.load("OMI-2")["nits_recorded"], ["a.go:L1: nit: one"])
        self.assertIn("review: 1 nit(s) recorded as findings", self.runs.read("OMI-2", "summary.md"))

    def test_no_keys_records_nothing(self):
        # Catches: every line marked recorded when `finding add` returned no key.
        self.assertIsNone(review(self.ports("a.go:L1: nit: one\n", []), self.sq, "OMI-2"))
        self.assertEqual(self.state.load("OMI-2")["nits_recorded"], [])
        self.assertNotIn("nit(s) recorded", self.runs.read("OMI-2", "summary.md"))

    def test_partly_recorded_nits_do_not_stamp_reviewed_patch(self):
        # Catches: a passed review stamping reviewed_patch_id when only some fresh nits were
        # recorded, so the next review of the same patch is skipped and the rest are never retried.
        self.state.states["OMI-2"]["gated_patch_id"] = "patch-1"
        review_text = "a.go:L1: nit: one\nb.go:L2: nit: two\n"
        self.assertIsNone(review(self.ports(review_text, ["F-1"]), self.sq, "OMI-2"))
        self.assertIsNone(self.state.load("OMI-2").get("reviewed_patch_id"))
        self.assertEqual(len(self.agents.runs_called), 1)
        # The next review runs again (not skipped) and retries the unrecorded nit.
        self.assertIsNone(review(self.ports(review_text, ["F-1", "F-2"]), self.sq, "OMI-2"))
        self.assertEqual(self.state.load("OMI-2").get("reviewed_patch_id"), "patch-1")


class ReviewInMemory(unittest.TestCase):
    """review keeps the previous review, lists the gate logs and reads review.md through `p.runs`."""

    def setUp(self):
        self.runs = FakeFiles(runs={"OMI-2": {"review.md": "a.go:L1: bug: old\n", "gate-omi-check.log": "",
                                              "gate-api-1.log": "", "summary.md": ""}})
        self.state = FakeState({"OMI-2": {"gated_sha": "g1"}})
        self.sq = SimpleNamespace(base_branch="develop", constraints=None)

    def ports(self, review_text):
        self.agents = ReviewAgents(self.runs, review_text)
        return pipeline_fake_ports(board=FakeBoard(item=dict(ITEM)), state=self.state, runs=self.runs,
                                   agents=self.agents)

    def test_clean_review_moves_previous_and_names_gate_logs(self):
        # Catches: review.md not moved to review-previous.md, or the request missing the gate logs.
        self.assertIsNone(review(self.ports("No findings.\n"), self.sq, "OMI-2"))
        self.assertEqual(self.runs.read("OMI-2", "review-previous.md"), "a.go:L1: bug: old\n")
        self.assertEqual(self.runs.read("OMI-2", "review.md"), "No findings.\n")
        self.assertEqual(self.agents.refreshed, ["OMI-2"])   # the packet is current before the request
        request = self.runs.read("OMI-2", "review-request.md")
        self.assertIn("Gate logs (tests already ran; do not re-run them): "
                      "/runs/OMI-2/gate-api-1.log, /runs/OMI-2/gate-omi-check.log\n", request)
        self.assertIn("Diff to review: `git diff origin/develop...HEAD`", request)
        self.assertEqual(self.state.load("OMI-2")["reviewed_sha"], "g1")

    def test_fix_verdict_with_unreadable_finding_stops(self):
        # Catches: a `fix` verdict above a line no pattern reads merging the task unseen.
        stop = review(self.ports("Verdict: fix\n\na.go line 2 - risk - new\n"), self.sq, "OMI-2")
        self.assertEqual((stop.kind, stop.detail), ("findings", "runs/OMI-2/review.md"))

    def test_findings_stop_names_review_md(self):
        # Catches: a review with findings read from anywhere but runs/<KEY>/review.md.
        stop = review(self.ports("b.go:L2: bug: new\n"), self.sq, "OMI-2")
        self.assertEqual((stop.kind, stop.detail), ("findings", "runs/OMI-2/review.md"))

    def test_no_review_md_blocks_and_forgets_the_session(self):
        # Catches: a reviewer that wrote nothing passing the review, or its session kept for a resume.
        stop = review(self.ports(None), self.sq, "OMI-2")
        self.assertEqual((stop.kind, stop.detail), ("blocked", "reviewer wrote no review.md"))
        self.assertIsNone(self.state.load("OMI-2")["reviewed_sha"])


if __name__ == "__main__":
    unittest.main()
