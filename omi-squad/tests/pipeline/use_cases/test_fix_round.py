"""fix_round: a round failing on infrastructure is not an attempt."""
import dataclasses
import json
import unittest
from unittest import mock

from fake_squad import PipelineBase
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases.fix_round import fix_round
from omi_squad.pipeline.use_cases.run_task import _nudge_no_report
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError


class FakeAgents:
    """The agents port with a scripted `resume`: returns `outcome`, or raises `error`."""

    def __init__(self, outcome=None, error=None, last=None):
        self.outcome, self.error, self.last = outcome, error, last
        self.resumed, self.profiles, self.prefer = [], [], []

    def refresh_packet(self, key):
        pass

    def last_run(self, key, role):
        return self.last

    def resume(self, key, message_file, profile=None, prefer=None):
        self.resumed.append((key, message_file))
        self.profiles.append(profile)
        self.prefer.append(prefer)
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
        agents.resume = lambda key, message_file, profile=None, prefer=None: \
            order.append(("resume", key)) or Outcome("ok", "")
        fix_round(dataclasses.replace(self.ports(), agents=agents), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(order, [("refresh", "OMI-2"), ("resume", "OMI-2")])

    def test_round_file_named_in_state_before_the_engineer_runs(self):
        # Catches: the round's file not recorded, so an infra stop at the resume names an older message
        # (the latest numbered fix file) instead of the round's own, and the engineer never sees it.
        self._counted_round_due()
        agents = FakeAgents(outcome=Outcome("ok", ""))
        seen = []

        def resume(key, message_file, profile=None, prefer=None):
            state = RunState(self.sq).load(key)
            seen.append((state.get("round_file"), state.get("round_counted")))
            return Outcome("ok", "")

        agents.resume = resume
        fix_round(dataclasses.replace(self.ports(), agents=agents), self.sq, "OMI-2", "/runs/OMI-2/gate-fail-1.md")
        self.assertEqual(seen, [("gate-fail-1.md", True)])
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_file"], "gate-fail-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_counted"], True)

    def test_round_file_named_in_state_when_the_resume_raises_infra(self):
        # Catches: the round's file saved only after a successful resume, so an InfraError at the resume
        # parks the stop naming an older message than the one that was never answered.
        self._counted_round_due()
        p = dataclasses.replace(self.ports(), agents=FakeAgents(error=InfraError("docker down")))
        with self.assertRaises(InfraError):
            fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/gate-fail-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_file"], "gate-fail-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["round_counted"], True)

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

        def resume(key, message_file, profile=None, prefer=None):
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


class FixRoundProfile(PipelineBase):
    """After two failed rounds on one profile, the next counted round prefers another profile of the level."""

    def _due(self, **state):
        self.board.call("edit", "OMI-2", "--level", "medium")
        self.board.call("squad-config", "profile", "add", "eng-b", "--role", "engineer",
                        "--model", "sonnet", "--effort", "medium", "--level", "medium")
        self.board.call("agent-run", "add", "OMI-2", "--slot", "engineer", "--profile", "engineer",
                        "--outcome", "ok")
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        saved = RunState(self.sq).load("OMI-2")
        saved.update(attempts=0, last_stop="findings", **state)
        RunState(self.sq).save("OMI-2", saved)

    def test_two_failed_rounds_move_the_next_one_to_the_other_profile(self):
        # Catches: a second failed round on A leaving the next counted round on A instead of B.
        self._due()
        agents = FakeAgents(outcome=Outcome("ok", ""), last={"profile": "engineer"})
        p = dataclasses.replace(self.ports(), agents=agents)
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(agents.prefer, [None, "eng-b"])
        saved = RunState(self.sq).load("OMI-2")
        self.assertEqual((saved["attempts"], saved["profile_fails"], saved["round_failed_profile"]),
                         (2, {"engineer": 2}, "engineer"))

    def test_named_profile_stays_on_a(self):
        # Catches: `run --profile A` not staying on A when the gate fails twice.
        self._due()
        agents = FakeAgents(outcome=Outcome("ok", ""), last={"profile": "engineer"})
        p = dataclasses.replace(self.ports(), agents=agents)
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="engineer")
        self.assertEqual(RunState(self.sq).load("OMI-2")["named_profile"], "engineer")
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="engineer")
        self.assertEqual((agents.profiles, agents.prefer), (["engineer", "engineer"], [None, None]))
        self.assertEqual(RunState(self.sq).load("OMI-2")["named_profile"], "engineer")

    def test_infra_round_keeps_as_before_its_profile_count(self):
        # Catches: a counted round ending as infra counting as a failure of its profile.
        self._due()
        agents = FakeAgents(outcome=Outcome("infra", "provider down"), last={"profile": "engineer"})
        p = dataclasses.replace(self.ports(), agents=agents)
        stop = fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual((stop.kind, agents.prefer), ("infra", [None]))
        saved = RunState(self.sq).load("OMI-2")
        self.assertEqual((saved["attempts"], saved["profile_fails"], saved.get("round_failed_profile")),
                         (0, {}, None))
        agents.outcome = Outcome("ok", "")
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(agents.prefer, [None, None])
        self.assertEqual(RunState(self.sq).load("OMI-2")["profile_fails"], {"engineer": 1})

    def test_named_profile_infra_does_not_refund_the_automatic_charge(self):
        # Catches: `fix --profile B` ending as infra undoing the automatic round's charge to A.
        self._due()
        agents = FakeAgents(outcome=Outcome("ok", ""), last={"profile": "engineer"})
        p = dataclasses.replace(self.ports(), agents=agents)
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual(RunState(self.sq).load("OMI-2")["profile_fails"], {"engineer": 1})
        agents.outcome = Outcome("infra", "provider down")
        fix_round(p, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="eng-b")
        saved = RunState(self.sq).load("OMI-2")
        self.assertEqual(saved["profile_fails"], {"engineer": 1})
        self.assertEqual(saved["named_profile"], "eng-b")

    def test_nudge_or_cut_off_resume_after_the_change_to_b_runs_on_b(self):
        # Catches: an uncounted resume after the move to B passing A's profile or prefer, so it runs on A.
        self._due()
        folder = self.fake.runs("OMI-2")
        (folder / "run-3.json").write_text(json.dumps({"meta": {
            "role": "engineer", "profile": "eng-b", "model": "sonnet", "harness": "claudecode"},
            "stdout": ""}), encoding="utf-8")
        p = self.ports()
        self.assertEqual(p.agents.last_run("OMI-2", "engineer")["profile"], "eng-b")
        seen = []

        def agent_run(ports, sq, key, **kwargs):
            seen.append((kwargs["profile"], kwargs["prefer"]))
            return Outcome("ok", "")

        with mock.patch.object(dispatch_use, "agent_run", agent_run):
            for stop in (Stop("OMI-2", "no_report", ""), Stop("OMI-2", "cut_off", "output limit")):
                self.assertIsNone(_nudge_no_report(p, self.sq, "OMI-2", stop, counted=False))
        self.assertEqual(seen, [(None, "eng-b"), (None, "eng-b")])


if __name__ == "__main__":
    unittest.main()
