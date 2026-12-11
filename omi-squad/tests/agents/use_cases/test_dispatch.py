"""Dispatch with fake ports: design check, lock, stage move, then agent_run."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_ports import FakeBoard, FakeClock, FakeContainers, FakeJobs, FakeState, fake_ports
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases.dispatch import dispatch
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain.squad import Squad


class DispatchFakes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.sq = Squad(root=Path(self._tmp.name), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")

    def tearDown(self):
        self._tmp.cleanup()

    def test_dispatch_checks_design_locks_and_moves_stage_first(self):
        board = FakeBoard()
        ports = fake_ports(board=board)
        with mock.patch.object(dispatch_use.build_packet, "check_design") as check, \
                mock.patch.object(dispatch_use, "agent_run", return_value=Outcome("ok", "")) as run, \
                mock.patch.object(dispatch_use, "collect", return_value=None) as collect:
            dispatch(ports, self.sq, "OMI-2", "engineer", None, None)
        check.assert_called_once()
        self.assertEqual([c[0] for c in board.calls], ["show", "lock", "move_stage"])
        run.assert_called_once()
        collect.assert_not_called()

    def test_dispatch_collects_when_agent_run_ends_without_outcome(self):
        board = FakeBoard()
        ports = fake_ports(board=board)
        with mock.patch.object(dispatch_use.build_packet, "check_design"), \
                mock.patch.object(dispatch_use, "agent_run", return_value=None), \
                mock.patch.object(dispatch_use, "collect", return_value="collected") as collect:
            self.assertEqual(dispatch(ports, self.sq, "OMI-2", None, None, None), "collected")
        collect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
