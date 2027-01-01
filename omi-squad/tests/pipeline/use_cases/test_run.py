"""run's finish: the idle step keeps the groups of a plan-level review and of a release; `_safe` and the run
folder through `p.runs`."""
import dataclasses
import unittest
from types import SimpleNamespace
from unittest import mock

from fake_ports import FakeBoard, FakeFiles, FakeMergeLock, FakeState, pipeline_fake_ports
from fake_squad import PipelineBase
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases import run_task as run_task_use
from omi_squad.pipeline.use_cases.run import _free_unstarted, _safe, finish, run
from omi_squad.shared.domain.errors import ConfigError, InfraError, SquadError


class FinishKeepsPlanGroups(PipelineBase):
    def test_finish_keeps_review_plan_group(self):
        # Catches: a finishing run stopping the review-plan container of a plan-level item while its review runs.
        # The fixture's feature item is OMI-1 (the packet names OMI-3; the fixture has no OMI-3 feature).
        reviewer = f"omi-1-ws-reviewer-{self.sq.label}"
        self.fake.docker.running.add(reviewer)
        self.fake.docker.labels[reviewer] = {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("OMI-1", self.fake.stop_keeps[-1])
        self.assertNotIn("OMI-2", self.fake.stop_keeps[-1])
        self.assertIn(reviewer, self.fake.docker.running)

    def test_finish_ignores_a_plan_level_item_at_an_active_stage(self):
        # Catches: a change (plan-level, not a task) at an active stage counted as a running task, so finish
        # never syncs the repos or stops the containers.
        key = self.board.call("add", "change", "Reshape", "--repo", "sandbox/api")["key"]
        self.board.move_stage(key, "gate")
        finish(self.ports(), self.sq, [])
        self.assertEqual(len(self.fake.stop_alls), 1)
        self.assertIn(key, self.fake.stop_keeps[-1])

    def test_finish_keeps_release_group(self):
        # Catches: a finishing run stopping the release container while a release is still running.
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("release", self.fake.stop_keeps[-1])


class FinishSuiteAfterMerge(PipelineBase):
    RELATED = [{"run": "pytest -q", "related": {"run": "pytest -q {tests}", "match": "tests/**/test_*.py"}}]

    def _related_sq(self):
        return dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], verify=self.RELATED)])

    def _ports(self, sq, repos=("sandbox/api",)):
        """The workspace's ports with `plan.repos` and `repos.repo_of` for the given repos."""
        by_app = {app["path"]: "/".join(app["path"].split("/")[:2]) for app in sq.apps}
        return dataclasses.replace(self.ports(),
                                   plan=SimpleNamespace(repos=lambda: list(repos), sync=lambda repo: None),
                                   repos=SimpleNamespace(repo_of=lambda path: by_app[path]))

    def test_finish_does_not_run_the_suite_without_related(self):
        # Catches: the full suite running after a wave in a workspace whose gates run the whole command.
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge") as suite:
            self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
            suite.assert_not_called()

    def test_finish_defers_the_suite_while_a_task_is_still_running(self):
        # Catches: a command ending while another task runs running the suite, instead of the last command to end.
        sq = self._related_sq()
        self.board.move_stage("OMI-3", "gate")
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge") as suite:
            self.assertEqual(self.kinds(run(self.ports(), sq, ["OMI-2"])), [("OMI-2", "merged")])
            suite.assert_not_called()
            suite.return_value = Stop("sandbox/api", "suite_fail", "the full suite fails on develop:\nred")
            self.board.move_stage("OMI-3", "done")
            stops = finish(self.ports(), sq, [])
            self.assertIn(("sandbox/api", "suite_fail"), self.kinds(stops))
        self.assertEqual((suite.call_args.args[1], suite.call_args.args[2]), (sq, "sandbox/api"))

    def test_stop_all_runs_before_the_suite_and_never_after_it(self):
        # Catches: a suite starting before `stop_all`, or a second `stop_all` stopping the suite's containers.
        sq = self._related_sq()
        seen = []
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge",
                        side_effect=lambda p, s, repo: seen.append(len(self.fake.stop_alls))):
            finish(self.ports(), sq, [])
        self.assertEqual(seen, [1])
        self.assertEqual(len(self.fake.stop_alls), 1)

    def test_keep_holds_every_repos_suite_group(self):
        # Catches: `stop_all` killing another repo's suite group, or two repos sharing one group/owner.
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], path=path, verify=self.RELATED)
                                                for path in ("sandbox/api", "sandbox/web")])
        p = self._ports(sq, ("sandbox/api", "sandbox/web"))
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge", return_value=None) as suite:
            finish(p, sq, [])
        self.assertIn("suite-sandbox--api", self.fake.stop_keeps[-1])
        self.assertIn("suite-sandbox--web", self.fake.stop_keeps[-1])
        self.assertEqual([c.args[2] for c in suite.call_args_list], ["sandbox/api", "sandbox/web"])

    def test_a_squad_error_from_one_suite_keeps_other_stops_and_runs_the_next(self):
        # Catches: a repo without a hub breaking `finish`, losing the run's merged stops or the other suites.
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], path=path, verify=self.RELATED)
                                                for path in ("sandbox/api", "sandbox/web")])
        p = self._ports(sq, ("sandbox/api", "sandbox/web"))
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge",
                        side_effect=[SquadError("sandbox/api: no hub"),
                                     Stop("sandbox/web", "suite_fail", "the full suite fails on develop:\nred")]) \
                as suite:
            result = finish(p, sq, [Stop("OMI-2", "merged", "sha")])
        self.assertIn(("sandbox/api", "infra"), self.kinds(result))
        self.assertIn(("OMI-2", "merged"), self.kinds(result))
        self.assertIn(("sandbox/web", "suite_fail"), self.kinds(result))
        self.assertEqual([c.args[2] for c in suite.call_args_list], ["sandbox/api", "sandbox/web"])

    def test_a_bad_related_setting_gives_an_infra_stop_and_keeps_the_run(self):
        # Catches: `has_related` outside the try aborting `finish` and losing the run's stops and other suites.
        sq = dataclasses.replace(
            self.sq, apps=[dict(self.sq.apps[0], path="sandbox/api", verify=[
                {"run": "pytest -q", "related": {"run": "pytest -q", "match": "tests/**/test_*.py"}}]),
                           dict(self.sq.apps[0], path="sandbox/web", verify=self.RELATED)])
        p = self._ports(sq, ("sandbox/api", "sandbox/web"))
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge",
                        return_value=Stop("sandbox/web", "suite_fail", "the full suite fails on develop:\nred")) as suite:
            result = finish(p, sq, [Stop("OMI-2", "merged", "sha")])
        self.assertIn(Stop("sandbox/api", "infra",
                           ".omi/omi-setting.json: sandbox/api: 'verify' entry 1: "
                           "'related' needs a 'run' with {tests} and a 'match'"), result)
        self.assertIn(("OMI-2", "merged"), self.kinds(result))
        self.assertIn(("sandbox/web", "suite_fail"), self.kinds(result))
        self.assertEqual([c.args[2] for c in suite.call_args_list], ["sandbox/web"])

    def test_a_config_error_from_the_suite_gives_an_infra_stop_and_keeps_the_run(self):
        # Catches: a bad setting in `full_suite` (OMI_GATE_CPUS) aborting `finish` and losing the run's stops.
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], path=path, verify=self.RELATED)
                                                 for path in ("sandbox/api", "sandbox/web")])
        p = self._ports(sq, ("sandbox/api", "sandbox/web"))
        with mock.patch("omi_squad.pipeline.use_cases.run.suite_after_merge",
                        side_effect=[ConfigError("OMI_GATE_CPUS must be a whole number above 0"),
                                     Stop("sandbox/web", "suite_fail", "the full suite fails on develop:\nred")]) \
                as suite:
            result = finish(p, sq, [Stop("OMI-2", "merged", "sha")])
        self.assertIn(Stop("sandbox/api", "infra", "OMI_GATE_CPUS must be a whole number above 0"), result)
        self.assertIn(("OMI-2", "merged"), self.kinds(result))
        self.assertIn(("sandbox/web", "suite_fail"), self.kinds(result))
        self.assertEqual([c.args[2] for c in suite.call_args_list], ["sandbox/api", "sandbox/web"])


class UnlockingBoard(FakeBoard):
    def unlock(self, key):
        self.calls.append(("unlock", key))
        return []


class SafeInMemory(unittest.TestCase):
    """`_safe` finds started work and the retry line through `p.runs`."""

    def setUp(self):
        self.runs = FakeFiles()
        self.state = FakeState()
        self.board = UnlockingBoard(item={"key": "OMI-2", "stage": "gate"})
        self.p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs)

    def _retry_then_infra(self, p, sq, key, **opts):
        """A retry round that resets attempts (recorded in state), then errors out on infrastructure."""
        state = p.state.load(key)
        state["retries"] = [3]
        p.state.save(key, state)
        raise InfraError("docker down")

    def test_files_check_finding_is_refused_and_freed(self):
        from omi_squad.shared.domain.errors import SquadError

        with mock.patch.object(run_task_use, "run_task",
                               side_effect=SquadError("files-check against develop found pkg/use_x.py")):
            stop = _safe(self.p, None, "OMI-2", {})
        self.assertEqual(stop.kind, "refused")
        self.assertIn(("unlock", "OMI-2"), self.board.calls)
        self.assertIn(("move_stage", "OMI-2", "ready"), self.board.calls)

    def test_task_holds_live_lock_while_it_runs(self):
        from fake_ports import FakeMergeLock
        lock = FakeMergeLock()
        p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs, merge_lock=lock)
        seen = []

        def fake(p, sq, key, **opts):
            seen.append(key in {n.removeprefix("live-") for n in lock.held})
            return Stop(key, "merged")
        with mock.patch.object(run_task_use, "run_task", fake):
            _safe(p, None, "OMI-2", {})
        self.assertEqual(seen, [True])
        self.assertNotIn("live-OMI-2", lock.held)

    def test_live_lock_comes_from_lock_live(self):
        # Catches: `_safe` taking the live lock once with `lock`, so a probe leaves the task with none.
        from fake_ports import FakeMergeLock
        lock = FakeMergeLock()
        p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs, merge_lock=lock)
        with mock.patch.object(run_task_use, "run_task", lambda p, sq, key, **o: Stop(key, "merged")):
            _safe(p, None, "OMI-2", {})
        self.assertEqual(lock.calls, [("lock_live", "live-OMI-2"), ("lock", "live-OMI-2"), ("unlock", "live-OMI-2")])

    def test_a_held_live_lock_is_refused_and_changes_nothing(self):
        # Catches: a second command on a live item freeing its locks and stage, or running beside it.
        lock = FakeMergeLock(held={"live-OMI-2"})
        p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs, merge_lock=lock)
        with mock.patch.object(run_task_use, "run_task", side_effect=AssertionError("must not run")):
            stop = _safe(p, None, "OMI-2", {"start": "recover"})
        self.assertEqual((stop.kind, stop.detail), ("refused", "another command is running this item"))
        self.assertEqual([c for c in self.board.calls if c[0] != "show"], [])
        self.assertIn("live-OMI-2", lock.held)

    def test_an_unrescued_first_run_is_not_freed(self):
        # Catches: a failed rescue of a first run (no run file yet) putting the item back to ready, so the next
        # `run` resets the branch over the engineer's commits.
        self.runs.write("OMI-2", "running.json", "{}")
        with mock.patch.object(run_task_use, "run_task", lambda p, sq, key, **o: Stop(key, "infra", "docker down")):
            stop = _safe(self.p, None, "OMI-2", {"start": "recover"})
        self.assertEqual(stop.kind, "infra")
        self.assertEqual([c for c in self.board.calls if c[0] != "show"], [])

    def test_a_group_is_refused_and_nothing_changes(self):
        # Catches: a group's pipeline running, locking or freeing its locks and stage instead of being refused.
        lock = FakeMergeLock()
        self.board.item = {"key": "OMI-5", "repo": "sandbox/api", "kind": "task", "stage": "ready", "status": "todo",
                           "parent": "OMI-1", "sub_tasks": ["OMI-7", "OMI-8"]}
        p = pipeline_fake_ports(board=self.board, state=self.state, runs=self.runs, merge_lock=lock)
        with mock.patch.object(run_task_use, "run_task", side_effect=AssertionError("must not run")):
            stop = _safe(p, None, "OMI-5", {})
        self.assertEqual(stop, Stop("OMI-5", "refused", "it has sub-tasks: run them instead: OMI-7, OMI-8"))
        self.assertEqual([c for c in self.board.calls if c[0] != "show"], [])
        self.assertEqual(lock.calls, [])

    def test_a_sub_task_of_a_half_done_group_is_refused_and_nothing_changes(self):
        # Catches: a sub-task running while its group still has work of its own (split not handed over yet).
        class GroupBoard(UnlockingBoard):
            def show(self, key):
                self.calls.append(("show", key))
                if key == "OMI-5":
                    return {"key": "OMI-5", "repo": "sandbox/api", "kind": "task", "stage": "waiting",
                            "status": "blocked", "parent": "OMI-1", "sub_tasks": ["OMI-7", "OMI-8"]}
                return dict(self.item)

        self.board.item = {"key": "OMI-7", "repo": "sandbox/api", "kind": "task", "stage": "ready",
                           "status": "todo", "parent": "OMI-5"}
        board = GroupBoard(item=self.board.item)
        lock = FakeMergeLock()
        p = pipeline_fake_ports(board=board, state=self.state, runs=self.runs, merge_lock=lock)
        with mock.patch.object(run_task_use, "run_task", side_effect=AssertionError("must not run")):
            stop = _safe(p, None, "OMI-7", {})
        self.assertEqual(stop, Stop("OMI-7", "refused",
                                    "OMI-5 above it has work of its own: run 'omi_squad.py split OMI-5' first"))
        self.assertEqual([c for c in board.calls if c[0] != "show"], [])
        self.assertEqual(lock.calls, [])

    def test_a_board_error_of_the_group_check_is_a_stop(self):
        # Catches: a read error of the group check killing the worker thread, or freeing an unknown/deleted item.
        class MissingBoard(UnlockingBoard):
            def show(self, key):
                self.calls.append(("show", key))
                raise SquadError("unknown item OMI-2 (deleted 2026-01-01)")

        missing = pipeline_fake_ports(board=MissingBoard(), state=self.state, runs=self.runs,
                                      merge_lock=FakeMergeLock())
        with mock.patch.object(run_task_use, "run_task",
                               side_effect=SquadError("unknown item OMI-2 (deleted 2026-01-01)")):
            stop = _safe(missing, None, "OMI-2", {})
        self.assertEqual((stop.key, stop.kind, stop.detail),
                         ("OMI-2", "refused", "unknown item OMI-2 (deleted 2026-01-01)"))

        class DownBoard(UnlockingBoard):
            def show(self, key):
                self.calls.append(("show", key))
                raise InfraError("board gone")

        lock = FakeMergeLock()
        down = pipeline_fake_ports(board=DownBoard(), state=self.state, runs=self.runs, merge_lock=lock)
        with mock.patch.object(run_task_use, "run_task", side_effect=AssertionError("must not run")):
            stop = _safe(down, None, "OMI-2", {})
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-2", "infra", "board gone"))
        self.assertEqual(down.board.calls, [("show", "OMI-2")])
        self.assertEqual(lock.calls, [])

    def test_run_returns_infra_stop_when_the_worker_raises(self):
        # Catches: `run` raising KeyError for a key whose `_safe` itself raised (F-151).
        class Parallel:
            def each(self, work, keys, done):
                for k in keys:
                    try:
                        done(k, work(k))
                    except Exception:
                        pass
        images = mock.Mock()
        p = dataclasses.replace(self.p, parallel=Parallel(), images=images)
        with mock.patch("omi_squad.pipeline.use_cases.run._safe", side_effect=ValueError("corrupt state")), \
                mock.patch("omi_squad.pipeline.use_cases.run.finish", side_effect=lambda p, sq, r: r):
            stops = run(p, None, ["OMI-2"])
        self.assertEqual([(s.key, s.kind) for s in stops], [("OMI-2", "infra")])

    def test_run_records_a_crashed_worker_as_infra(self):
        # Catches: an unexpected exception in run_task killing the worker thread, so `run` meets a
        # missing key in `stops` (KeyError) instead of an infra stop naming the failure.
        def crash(p, sq, key, **opts):
            raise RuntimeError("worker exploded")
        with mock.patch.object(run_task_use, "run_task", crash):
            stop = _safe(self.p, None, "OMI-2", {})   # must not raise
        self.assertEqual(stop.key, "OMI-2")
        self.assertEqual(stop.kind, "infra")
        self.assertIn("RuntimeError", stop.detail)
        self.assertIn("worker exploded", stop.detail)

    def test_board_down_on_the_free_path_still_returns_the_stop(self):
        # Catches: a crashed worker's infra stop re-raising when the board is down on
        # `_free_unstarted` (unlock -> ValueError from bad `list --json`), killing the
        # thread so `run` meets a missing key in `stops` instead of the stop, unfreed.
        class DownBoard(UnlockingBoard):
            def unlock(self, key):
                self.calls.append(("unlock", key))
                raise ValueError("bad list --json")
        p = pipeline_fake_ports(board=DownBoard(item={"key": "OMI-2", "stage": "gate"}),
                                state=self.state, runs=self.runs)

        def crash(p, sq, key, **opts):
            raise RuntimeError("worker exploded")

        with mock.patch.object(run_task_use, "run_task", crash):
            stop = _safe(p, None, "OMI-2", {})   # must not raise
        self.assertEqual(stop.kind, "infra")
        self.assertIn("RuntimeError", stop.detail)
        self.assertIn(("unlock", "OMI-2"), p.board.calls)   # the free was attempted, then given up

    def test_free_unstarted_frees_only_without_a_run_file(self):
        # Catches: a stop after an engineer run started (run-<n>.json) freed back to ready, losing its work.
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        _free_unstarted(self.p, None, "OMI-2", Stop("OMI-2", "refused", "x"))
        self.assertNotIn(("unlock", "OMI-2"), self.board.calls)
        _free_unstarted(self.p, None, "OMI-3", Stop("OMI-3", "refused", "x"))
        self.assertIn(("unlock", "OMI-3"), self.board.calls)

    def test_errored_retry_round_writes_the_retry_line_once(self):
        # Catches: a retry round that raised leaving no retry line in summary.md, or writing it twice.
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        with mock.patch.object(run_task_use, "run_task", self._retry_then_infra):
            stop = _safe(self.p, None, "OMI-2", {})
            self.assertEqual((stop.kind, stop.detail),
                             ("infra", "docker down; resume with `omi_squad.py gate OMI-2`"))
            self.assertEqual(self.runs.read("OMI-2", "summary.md"), "\nretry: attempts reset by main (was 3)\n")
            self.state.save("OMI-2", {"retries": []})
            _safe(self.p, None, "OMI-2", {})   # the line is already there: not written again
        self.assertEqual(self.runs.read("OMI-2", "summary.md"), "\nretry: attempts reset by main (was 3)\n")

    def test_an_infra_crash_at_a_fix_round_names_that_round(self):
        # Catches: an InfraError raised in `run_task` (a resume that fails before any outcome) parked by
        # `_safe` naming the latest numbered fix file instead of the state-recorded round file, so main
        # resends an answered message and the engineer never sees this round's.
        self.runs.write("OMI-2", "run-1.json", "{}\n")
        self.runs.write("OMI-2", "fix-99.md", "older\n")
        self.state.save("OMI-2", {"round_file": "gate-fail-1.md"})
        self.board.item["stage"] = "fixing"
        with mock.patch.object(run_task_use, "run_task", side_effect=InfraError("docker down")):
            stop = _safe(self.p, None, "OMI-2", {"start": "fix"})
        self.assertEqual((stop.kind, stop.detail),
                         ("infra", "docker down; resume with `omi_squad.py fix OMI-2 .omi/squad/runs/OMI-2/gate-fail-1.md`"))


if __name__ == "__main__":
    unittest.main()
