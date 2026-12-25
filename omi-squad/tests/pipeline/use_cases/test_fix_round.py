"""fix_round: a round failing on infrastructure is not an attempt."""
import dataclasses
import unittest

from fake_squad import PipelineBase
from omi_squad.agents.domain.report import Outcome
from omi_squad.pipeline.use_cases.fix_round import fix_round
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError


class FakeAgents:
    """The agents port with a scripted `resume`: returns `outcome`, or raises `error`."""

    def __init__(self, outcome=None, error=None):
        self.outcome, self.error, self.resumed, self.profiles = outcome, error, [], []

    def refresh_packet(self, key):
        pass

    def resume(self, key, message_file, profile=None):
        self.resumed.append((key, message_file))
        self.profiles.append(profile)
        if self.error:
            raise self.error
        return self.outcome


class FixRoundInfra(PipelineBase):
    """A fix round that fails on infrastructure leaves attempts unchanged."""

    def _counted_round_due(self):
        """OMI-2 at one attempt, stopped at findings, with its fix message written."""
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state["attempts"] = 1
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-2", state)

    def test_fix_infra_failure_is_not_counted(self):
        # Catches: a fix round that fails on infrastructure (provider/Docker down) spending one of max_attempts.
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("infra", "provider down"))
        p = dataclasses.replace(self.ports(), agents=agents)
        stop = fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-2", "infra", "provider down"))
        self.assertEqual(agents.resumed, [("OMI-2", "/runs/OMI-2/fix-1.md")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)

    def test_profile_reaches_resume(self):
        # Catches: `fix --profile` dropped between the round and the agents port.
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("ok", ""))
        p = dataclasses.replace(self.ports(), agents=agents)
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="eng-b")
        self.assertEqual(agents.profiles, ["eng-b"])

    def test_packet_refreshed_before_resume(self):
        # Catches: the engineer resumed on a task.md older than the item's body.
        self._counted_round_due()
        order = []
        agents = FakeAgents(outcome=Outcome("ok", ""))
        agents.refresh_packet = lambda key: order.append(("refresh", key))
        agents.resume = lambda key, message_file, profile=None: order.append(("resume", key)) or Outcome("ok", "")
        fix_round(dataclasses.replace(self.ports(), agents=agents), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(order, [("refresh", "OMI-2"), ("resume", "OMI-2")])

    def test_round_file_named_in_state_before_the_engineer_runs(self):
        # Catches: the round's file not recorded, so an infra stop at the resume names an older message
        # (the latest numbered fix file) instead of the round's own, and the engineer never sees it.
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("ok", ""))
        seen = []

        def resume(key, message_file, profile=None):
            state = RunState(self.sq).load(key)
            seen.append((state.get("round_file"), state.get("round_counted")))
            return Outcome("ok", "")

        agents.resume = resume
        fix_round(dataclasses.replace(self.ports(), agents=agents), self.sq, "OMI-2", "/runs/OMI-2/gate-fail-1.md")
        self.assertEqual(seen, [("gate-fail-1.md", True)])
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_file"], "gate-fail-1.md")

    def test_round_file_named_in_state_when_the_resume_raises_infra(self):
        # Catches: the round's file saved only after a successful resume, so an InfraError at the resume
        # parks the stop naming an older message than the one that was never answered.
        self._counted_round_due()
        p = dataclasses.replace(self.ports(), agents=FakeAgents(error=InfraError("docker down")))
        with self.assertRaises(InfraError):
            fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/gate-fail-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_file"], "gate-fail-1.md")

    def _infra_rerun(self, counted, attempts, message, outcome):
        """A waiting item parked at infra by the round saved in state, rerun with its named fix command."""
        from omi_squad.pipeline.use_cases import run_task as run_task_use
        from omi_squad.pipeline.domain.stops import Stop
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text(message, encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=attempts, last_stop="infra",
                     round_file="fix-1.md", round_counted=counted)
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        seen = []

        def resume(key, message_file, profile=None):
            seen.append(message_file)
            return outcome

        agents = FakeAgents(outcome=outcome)
        agents.resume = resume
        ports = dataclasses.replace(self.ports(), agents=agents)

        def gate(p, sq, key):
            return False, "", [], Stop(key, "uncollected", "gate reached")

        with unittest.mock.patch.object(run_task_use, "gate", gate):
            stop = run_task_use.run_task(ports, self.sq, "OMI-2", start="fix",
                                         message_file="/runs/OMI-2/fix-1.md")
        return stop, seen

    def test_free_answer_rerun_after_infra_costs_no_attempt(self):
        # Catches (fix-1 1a): an answer to needs_decision parked at infra, rerun with its named fix command
        # at the attempt limit, spending an attempt or hitting max_attempts so the engineer never runs.
        stop, seen = self._infra_rerun(False, self.sq.max_attempts, "use orders\n",
                                       Outcome("infra", "docker down"))
        self.assertEqual(seen, ["/runs/OMI-2/fix-1.md"])
        self.assertEqual((stop.kind, RunState(self.sq).load("OMI-2")["attempts"]),
                         ("infra", self.sq.max_attempts))

    def test_counted_rerun_after_killed_round_costs_no_second_attempt(self):
        # Catches (fix-1 1b): a counted round already charged and refunded by its infra stop, rerun with
        # fix hitting infra again, spending a second attempt net so the counter reaches the limit.
        stop, seen = self._infra_rerun(True, self.sq.max_attempts - 1, "try again\n",
                                       Outcome("infra", "docker down"))
        self.assertEqual(seen, ["/runs/OMI-2/fix-1.md"])
        self.assertEqual((stop.kind, RunState(self.sq).load("OMI-2")["attempts"]),
                         ("infra", self.sq.max_attempts - 1))

    def test_saved_count_is_used_only_for_an_infra_stop(self):
        # Catches (fix-1 proof): a rerun whose last stop is not infra taking the parked round's saved
        # count, so a free answer rerun after findings spends no attempt.
        from omi_squad.pipeline.use_cases import run_task as run_task_use
        from omi_squad.pipeline.domain.stops import Stop
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("use orders\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=self.sq.max_attempts - 1, last_stop="findings",
                     round_file="fix-1.md", round_counted=False)
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        seen = []
        agents = FakeAgents(outcome=Outcome("ok", ""))
        agents.resume = lambda key, message_file, profile=None: seen.append(message_file) or Outcome("ok", "")
        ports = dataclasses.replace(self.ports(), agents=agents)

        def gate(p, sq, key):
            return False, "", [], Stop(key, "uncollected", "gate reached")

        with unittest.mock.patch.object(run_task_use, "gate", gate):
            run_task_use.run_task(ports, self.sq, "OMI-2", start="fix",
                                  message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(seen, ["/runs/OMI-2/fix-1.md"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_saved_count_is_used_only_for_the_parked_file(self):
        # Catches (fix-1 proof): a rerun with a different message than the parked round taking the saved
        # count, so its own round is free.
        from omi_squad.pipeline.use_cases import run_task as run_task_use
        from omi_squad.pipeline.domain.stops import Stop
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-2.md").write_text("again\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state.update(attempts=self.sq.max_attempts - 1, last_stop="infra",
                     round_file="fix-1.md", round_counted=False)
        RunState(self.sq).save("OMI-2", state)
        self.board.move_stage("OMI-2", "waiting")
        seen = []
        agents = FakeAgents(outcome=Outcome("ok", ""))
        agents.resume = lambda key, message_file, profile=None: seen.append(message_file) or Outcome("ok", "")
        ports = dataclasses.replace(self.ports(), agents=agents)

        def gate(p, sq, key):
            return False, "", [], Stop(key, "uncollected", "gate reached")

        with unittest.mock.patch.object(run_task_use, "gate", gate):
            run_task_use.run_task(ports, self.sq, "OMI-2", start="fix",
                                  message_file="/runs/OMI-2/fix-2.md")
        self.assertEqual(seen, ["/runs/OMI-2/fix-2.md"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    def test_counted_round_refunded_by_infra_is_counted_once_when_it_succeeds(self):
        # Catches (fix-1 1c): a counted round that hit infra and was refunded, whose named fix command
        # succeeds without counting it, so the round the engineer did run costs nothing.
        stop, seen = self._infra_rerun(True, self.sq.max_attempts - 1, "try again\n",
                                       Outcome("ok", ""))
        self.assertEqual(seen, ["/runs/OMI-2/fix-1.md"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], self.sq.max_attempts)

    CUT_OFF = "output limit: 32000 reasoning + 2 output tokens in one step"

    def test_counted_round_cut_off_twice_gives_attempt_back(self):
        # Catches: a counted gate-fail/conflict round whose resume is cut off by the output limit keeping
        # the attempt when the free resume is cut off too and the round ends as `infra` — unlike every
        # other infra stop, which is never an attempt (at 3/3 the rerun would hit max_attempts).
        from omi_squad.pipeline.use_cases.run_task import _nudge_no_report
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("cut_off", self.CUT_OFF))
        p = dataclasses.replace(self.ports(), agents=agents)
        stop = _nudge_no_report(p, self.sq, "OMI-2", fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md"),
                                counted=True)
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-2", "infra", self.CUT_OFF))
        self.assertEqual(agents.resumed, [("OMI-2", "/runs/OMI-2/fix-1.md"),
                                          ("OMI-2", "/runs/OMI-2/cutoff-resume.md")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)

    def test_counted_round_cut_off_once_then_ok_keeps_attempt(self):
        # Catches: a counted round whose first resume is cut off but whose free resume finishes giving the
        # attempt back: the round ran and counts, only the double cut-off ended it as infra.
        from omi_squad.pipeline.use_cases.run_task import _nudge_no_report
        from helpers import git
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("cut_off", self.CUT_OFF))
        p = dataclasses.replace(self.ports(), agents=agents)

        def resume(key, message_file, profile=None):
            agents.resumed.append((key, message_file))
            cwd = self.fake.host
            (cwd / "a.go").write_text("package a // fixed\n", encoding="utf-8")
            git(cwd, "add", "-A")
            git(cwd, "commit", "-q", "-m", "feat: OMI-2")
            git(cwd, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
                "HEAD:refs/heads/task/OMI-2")
            (self.fake.runs("OMI-2") / "report.md").parent.mkdir(parents=True, exist_ok=True)
            (self.fake.runs("OMI-2") / "report.md").write_text("Status: DONE\nRulings: none\n", encoding="utf-8")
            return Outcome("ok", "")

        agents.resume = resume
        stop = _nudge_no_report(p, self.sq, "OMI-2", fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md"),
                                counted=True)
        self.assertIsNone(stop)
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 2)

    def test_fix_infra_error_raised_is_not_counted(self):
        # Catches: a counted fix round whose resume raises InfraError (Docker/board down) spending the attempt:
        # the caller turns the exception into an infra stop, but the count taken before the raise was never refunded.
        self._counted_round_due()
        p = dataclasses.replace(self.ports(), agents=FakeAgents(error=InfraError("docker down")))
        with self.assertRaises(InfraError):
            fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)


if __name__ == "__main__":
    unittest.main()
