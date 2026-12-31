"""Dispatch with fake ports: design check, lock, stage move, then agent_run."""
import json
import subprocess
import unittest
from pathlib import PurePosixPath
from unittest import mock

import helpers  # noqa: F401
from fake_ports import (FakeBoard, FakeContainers, FakeFiles, FakeHarnesses, FakeJobs, FakeState, fake_ports,
                        item_with_plan)
from agents.use_cases.test_agent_run import _Adapter, _parsed
from omi_squad.agents.use_cases import dispatch as dispatch_use
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases.dispatch import dispatch, last_run, resume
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

    def test_last_run_is_the_roles_latest_by_number(self):
        # Catches: run-10 taken as older than run-9 (text order), or another role's run picked.
        files = FakeFiles(runs={"OMI-2": {
            f"run-{n}.json": json.dumps({"meta": {"role": role, "profile": f"p{n}"}, "stdout": ""})
            for n, role in ((9, "engineer"), (10, "engineer"), (11, "reviewer"))}})
        ports = fake_ports(files=files)
        self.assertEqual(last_run(ports, "OMI-2", "engineer")["profile"], "p10")
        self.assertIsNone(last_run(ports, "OMI-3", "engineer"))

    def _resume_ports(self, **kw):
        files = FakeFiles(runs={"OMI-2": {"run-1.json": json.dumps(
            {"meta": {"role": "engineer", "profile": "A", "model": "m"}, "stdout": ""})}})
        state = FakeState({"OMI-2": {"engineer_session": "s-1", "engineer_session_harness": "opencode"}})
        return fake_ports(files=files, state=state, **kw)

    def test_resume_with_profile_overrides_last(self):
        # Catches: `fix --profile B` still resuming on the last run's profile A.
        with mock.patch.object(dispatch_use, "agent_run", return_value=Outcome("ok", "")) as run:
            resume(self._resume_ports(), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="B")
        self.assertEqual((run.call_args.kwargs["profile"], run.call_args.kwargs["prefer"]), ("B", None))

    def test_resume_with_prefer_overrides_last(self):
        # Catches: `prefer` from a failed-round switch ignored in favour of the role's last profile.
        with mock.patch.object(dispatch_use, "agent_run", return_value=Outcome("ok", "")) as run:
            resume(self._resume_ports(), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", prefer="B")
        self.assertEqual((run.call_args.kwargs["profile"], run.call_args.kwargs["prefer"]), (None, "B"))

    def test_resume_without_profile_prefers_last(self):
        with mock.patch.object(dispatch_use, "agent_run", return_value=Outcome("ok", "")) as run:
            resume(self._resume_ports(), self.sq, "OMI-2", "/runs/OMI-2/fix-1.md")
        self.assertEqual((run.call_args.kwargs["profile"], run.call_args.kwargs["prefer"]), (None, "A"))

    def test_resume_profile_other_harness_runs_fresh(self):
        # Catches: a stored opencode session resumed on a claudecode profile.
        class Other(_Adapter):
            NAME = "opencode"

        class Fake(_Adapter):
            def build_cmd(self, task, *a):
                return ["fresh", f"read {task}"]
        picks = [{"profile": "B", "level": "medium", "harness": "fake", "model": "m", "effort": "low",
                  "account": "B"}]
        containers = FakeContainers(results=[subprocess.CompletedProcess([], 0, "out", "")])
        ports = self._resume_ports(board=FakeBoard(picks=picks), containers=containers,
                                   jobs=FakeJobs(job_results=[{"files": [], "ok": True}]),
                                   harnesses=FakeHarnesses({"fake": Fake([_parsed()]), "opencode": Other([])}))
        ports.files.runs["OMI-2"]["report.md"] = "Status: DONE\n"
        with mock.patch.object(dispatch_use, "collect", return_value=None):
            resume(ports, self.sq, "OMI-2", "/runs/OMI-2/fix-1.md", profile="B")
        argv = containers.execs[0][1] if containers.execs else []
        self.assertEqual(argv, ["fresh", "read /runs/OMI-2/task.md Then read /runs/OMI-2/fix-1.md and act on it."])


if __name__ == "__main__":
    unittest.main()
