"""A dispatch refused or failing on infrastructure: the item freed or parked."""
from unittest import mock

from fake_squad import PipelineBase
from omi_squad.entry import wiring
from omi_squad.pipeline.domain.stops import waits_for_main
from omi_squad.pipeline.use_cases import run_task
from omi_squad.pipeline.use_cases.run import run
from omi_squad.plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases import dispatch as agents_dispatch_mod
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError, SquadError


class RefusedDispatch(PipelineBase):
    def _dead_key(self):
        key = self.board.call("add", "task", "Dead task", "--repo", "sandbox/api")["key"]
        self.board.call("move", key, "--status", "cancelled", "--reason", "dropped")
        self.board.call("delete", key, "--reason", "dropped")
        return key

    def test_run_of_a_deleted_key_is_refused_without_a_traceback(self):
        # Catches: a deleted key's unlock error killing the worker thread instead of a refused stop.
        from helpers import run_cli
        key = self._dead_key()
        date = self.board.call("list", "--deleted")[0]["deleted_at"][:10]
        code, out, err = run_cli(self.sq.root, "run", key)
        self.assertEqual(code, 10)
        self.assertIn(f"{key} refused: unknown item {key} (deleted {date})", out)
        self.assertNotIn("Traceback", out + err)
        self.assertNotIn("worker thread died", out + err)

    def test_run_of_a_deleted_and_a_ready_key_refuses_one_and_runs_the_other(self):
        dead = self._dead_key()
        date = self.board.call("list", "--deleted")[0]["deleted_at"][:10]
        stops = run(self.ports(), self.sq, [dead, "OMI-2"])
        self.assertEqual(self.kinds(stops), [(dead, "refused"), ("OMI-2", "merged")])
        self.assertEqual(stops[0].detail, f"unknown item {dead} (deleted {date})")

    def test_refused_before_engineer_frees_item(self):
        # Catches: an item left locked and in stage running after dispatch failed before the engineer started (OMI-18).
        real = self.board.agent_run_start
        self.board.agent_run_start = mock.Mock(side_effect=SquadError("agent-run start refused"))
        try:
            stops = run(self.ports(), self.sq, ["OMI-2"])
        finally:
            self.board.agent_run_start = real
        self.assertEqual(self.kinds(stops), [("OMI-2", "refused")])
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertIn("OMI-2", [t["key"] for t in plan_next_tasks(wiring.plan_ports(self.sq, self.board), self.sq)])

    def test_infra_before_any_run_does_not_park(self):
        # Catches: F-25, a waiting hop and a stale stage_before_wait for an item that goes straight back to ready.
        with mock.patch.object(agents_dispatch_mod, "dispatch", mock.Mock(return_value=Outcome("infra", "slot gone"))):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertNotIn("stage_before_wait", RunState(self.sq).load("OMI-2"))

    def test_infra_after_engineer_ran_keeps_item(self):
        # Catches: started work freed for another run because the session id was not saved yet.
        with mock.patch.object(agents_dispatch_mod, "collect", mock.Mock(side_effect=InfraError("board gone"))):
            stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertTrue((self.fake.runs("OMI-2") / "run-1.json").exists())
        self.assertIsNone(RunState(self.sq).load("OMI-2")["engineer_session"])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertEqual(RunState(self.sq).load("OMI-2")["stage_before_wait"], "running")
        self.assertNotEqual(self.board.call("locks"), [])

    def test_board_infra_error_while_parking_keeps_every_stop(self):
        # Catches: a busy board (InfraError) during the park losing the other tasks' stops and the idle step.
        def broken(p, sq, key):
            p.board.move_stage(key, "gate")
            raise InfraError("slot gone")

        real = self.board.move_stage

        def move_stage(key, stage):
            if stage == "waiting":
                raise InfraError("board busy")
            return real(key, stage)

        with mock.patch.object(run_task, "gate", broken), mock.patch.object(self.board, "move_stage", move_stage):
            stops = run(self.ports(), self.sq, ["OMI-2", "OMI-3"])
        self.assertEqual([s.key for s in stops], ["OMI-2", "OMI-3"])
        self.assertIn("infra", [s.kind for s in stops])   # the other may be refused: the two race for one lock

    def test_infra_error_in_gate_after_a_run_parks_the_item(self):
        # Catches: an InfraError raised after a run started leaving the item at gate, outside `waiting` (OMI-88).
        self._infra_at_gate()
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("gate", "infra"))
        self.assertTrue(waits_for_main(self.board.show("OMI-2")))

    def test_push_failure_after_engineer_commits_keeps_its_commit_on_the_next_run(self):
        # Catches: the push failing after the engineer committed (its container work kept on the volume),
        # then the next run's prepare resetting the branch and dropping that commit (OMI-553).
        from helpers import git
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // first\n"})
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            if any(a.endswith("slot_job.py") for a in argv) and "finish" in argv:
                raise InfraError("docker push failed")
            return fake_exec(_c, slot, argv, **kwargs)
        with mock.patch.object(DockerContainers, "exec_", exec_):
            first_stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(first_stops), [("OMI-2", "infra")], first_stops)
        self.assertEqual(git(self.fake.hub(), "branch", "--list", "task/OMI-2"), "")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // second\n"})
        second_stops = run(self.ports(), self.sq, ["OMI-2"])
        self.assertEqual(self.kinds(second_stops), [("OMI-2", "merged")], second_stops)
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // first")


if __name__ == "__main__":
    unittest.main()
