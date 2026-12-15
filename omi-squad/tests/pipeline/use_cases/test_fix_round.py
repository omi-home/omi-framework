"""fix_round: a round failing on infrastructure is not an attempt."""
from unittest import mock

from fake_squad import PipelineBase, result_json
from omi_squad.pipeline.use_cases.run import run
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError


class FixRoundInfra(PipelineBase):
    """A fix round that fails on infrastructure leaves attempts unchanged."""

    def test_fix_infra_failure_is_not_counted(self):
        # Catches: a fix round that fails on infrastructure (provider/Docker down) spending one of max_attempts.
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        state = RunState(self.sq).load("OMI-2")
        state["attempts"] = 1
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-2", state)
        self.fake.agent = lambda slot, argv, cwd: result_json(session="s-1", ok=False)
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)

    def test_fix_infra_error_raised_is_not_counted(self):
        # Catches: a counted fix round whose resume raises InfraError (Docker/board down) spending the attempt:
        # _safe turns the exception into an infra stop, but the count taken before the raise was never refunded.
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        (self.fake.runs("OMI-2") / "run-1.json").write_text("{}", encoding="utf-8")   # a started round: _safe parks it
        state = RunState(self.sq).load("OMI-2")
        state["attempts"] = 1
        state["last_stop"] = "findings"
        RunState(self.sq).save("OMI-2", state)
        with mock.patch.object(agents_dispatch_mod, "resume", mock.Mock(side_effect=InfraError("docker down"))):
            stops = run(self.ports(), self.sq, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 1)


if __name__ == "__main__":
    unittest.main()
