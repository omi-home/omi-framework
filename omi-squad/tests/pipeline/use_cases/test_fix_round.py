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
        self.outcome, self.error, self.resumed = outcome, error, []

    def resume(self, key, message_file):
        self.resumed.append((key, message_file))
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
