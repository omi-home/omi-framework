"""Dispatch with fake ports: design check, lock, stage move, then agent_run."""
import json
import unittest
from pathlib import PurePosixPath
from unittest import mock

import helpers  # noqa: F401
from fake_ports import FakeBoard, FakeFiles, fake_ports, item_with_plan
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases.dispatch import dispatch, last_run
from omi_squad.shared.domain.squad import Squad


class DispatchFakes(unittest.TestCase):
    def setUp(self):
        self.sq = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")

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

    def test_dispatch_stops_before_the_engineer_on_an_importer(self):
        from omi_squad.shared.domain.errors import SquadError
        board = FakeBoard(item=item_with_plan(files_check=[
            {"task": 2, "kind": "importer", "path": "pkg/use_x.py", "module": "pkg/board.py",
             "line": "Task 2: pkg/use_x.py imports pkg/board.py, which this task deletes"}]))
        ports = fake_ports(board=board)
        with mock.patch.object(dispatch_use.build_packet, "check_design"), \
                mock.patch.object(dispatch_use, "agent_run", return_value=Outcome("ok", "")) as run:
            with self.assertRaises(SquadError) as ctx:
                dispatch(ports, self.sq, "OMI-2", "engineer", None, None)
        self.assertIn("pkg/use_x.py", str(ctx.exception))
        self.assertIn("pkg/board.py", str(ctx.exception))
        run.assert_not_called()
        self.assertNotIn("lock", [c[0] for c in board.calls])

    def test_files_check_finding_is_refused(self):
        # Catches: a files-check finding stopping at needs_decision (parked, unnamed command to free it)
        # instead of refusing, so `_free_unstarted` puts the item back to ready and main re-imports.
        from omi_squad.pipeline.use_cases import run as run_use
        from fake_ports import pipeline_fake_ports
        from omi_squad.shared.domain.errors import SquadError
        board = FakeBoard()
        ports = pipeline_fake_ports(board=board)
        with mock.patch.object(run_use.run_task_use, "run_task", side_effect=SquadError("files-check against develop found pkg/use_x.py")):
            stop = run_use._safe(ports, self.sq, "OMI-2", {})

    def test_last_run_is_the_roles_latest_by_number(self):
        # Catches: run-10 taken as older than run-9 (text order), or another role's run picked.
        files = FakeFiles(runs={"OMI-2": {
            f"run-{n}.json": json.dumps({"meta": {"role": role, "profile": f"p{n}"}, "stdout": ""})
            for n, role in ((9, "engineer"), (10, "engineer"), (11, "reviewer"))}})
        ports = fake_ports(files=files)
        self.assertEqual(last_run(ports, "OMI-2", "engineer")["profile"], "p10")
        self.assertIsNone(last_run(ports, "OMI-3", "engineer"))


if __name__ == "__main__":
    unittest.main()
