"""The merge queue (pipeline/use_cases/merge): drain, interrupted merges, hand-queued keys, the owner lock, cleanup."""
import dataclasses
import shutil
import time
import unittest
from unittest import mock
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from fake_ports import FakeBoard, FakeContainers, FakeFiles, FakeMergeLock, FakeState, FakeTrees, pipeline_fake_ports
from fake_squad import PipelineBase
from helpers import HUB_LOG, git, run_cli
from omi_squad.entry import wiring
from omi_squad.pipeline.adapters.merge_lock import MergeLock
from omi_squad.pipeline.domain.stops import Stop
from omi_squad.pipeline.use_cases import merge
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.domain.errors import InfraError


class DrainLock(unittest.TestCase):
    def test_drain_held_by_another_drainer_touches_nothing(self):
        # Catches: a second live drainer reading or changing the queue while the first holds the merge lock.
        board, lock = FakeBoard(), FakeMergeLock(held={"merge"})
        p = pipeline_fake_ports(board=board, merge_lock=lock)
        self.assertEqual(merge.drain_queue(p, None), [])
        self.assertEqual(board.calls, [])
        self.assertEqual(lock.calls, [("lock", "merge")])


class DrainLiveSign(unittest.TestCase):
    """A key no live run owns merges under its `live-<key>` lock (signing it), freed after the merge."""

    def board_with(self, key="OMI-2", stage="waiting"):
        class QueueBoard(FakeBoard):
            def __init__(self):
                super().__init__(item={"key": key, "repo": "sandbox/api", "stage": stage, "files": []})
                self.popped = False

            def queue(self, action, key=None):
                self.calls.append(("queue", action, key))
                if action == "list":
                    return []
                if action == "next":
                    if self.popped:
                        return None
                    self.popped = True
                    return {"key": key or "OMI-2"}
                return None

            def call(self, *args):
                self.calls.append(("call", args, None))
                return []
        return QueueBoard()

    def drain(self, board, lock, key="OMI-2"):
        p = pipeline_fake_ports(board=board, merge_lock=lock, state=FakeState())
        seen = []

        def merge_one(p, sq, key):
            seen.append(("merge_one", key, list(lock.calls)))
            return Stop(key, "merged", "abc")

        with mock.patch.object(merge, "merge_one", merge_one):
            stops = merge.drain_queue(p, SimpleNamespace(root=Path("/w")))
        return stops, seen

    def test_hand_queued_key_merges_under_its_live_lock(self):
        # Catches: a hand-queued key's old sign making it look stopped while `merge` merges it.
        lock = FakeMergeLock()
        stops, seen = self.drain(self.board_with(), lock)
        self.assertEqual(seen[0][:2], ("merge_one", "OMI-2"))
        self.assertIn(("lock_live", "live-OMI-2"), seen[0][2])
        self.assertIn(("unlock", "live-OMI-2"), lock.calls)
        self.assertLess(lock.calls.index(("lock_live", "live-OMI-2")),
                        lock.calls.index(("unlock", "live-OMI-2")))
        self.assertEqual(lock.calls[-1], ("unlock", "merge"))

    def test_live_owned_key_merges_without_its_live_lock(self):
        # Catches: a drainer taking the live lock of a key its live owner holds and signs.
        # `owner-OMI-2` is held, so the owner is alive in `_merge` and no live lock may be taken.
        lock = FakeMergeLock(held={"owner-OMI-2"})
        stops, seen = self.drain(self.board_with(stage="merging"), lock)
        self.assertEqual(seen[0][:2], ("merge_one", "OMI-2"))
        self.assertNotIn(("lock_live", "live-OMI-2"), seen[0][2])
        self.assertNotIn(("unlock", "live-OMI-2"), lock.calls)

    def test_queued_key_without_a_live_owner_merges_under_its_live_lock(self):
        # Catches: a key whose run was killed while its row was still `queued` (stage not
        # `waiting`, so not hand-queued) merging unsigned, reading stopped while `merge`
        # merges it. Its `owner-OMI-2` lock is free, so the drainer signs it for the merge.
        lock = FakeMergeLock()
        stops, seen = self.drain(self.board_with(stage="merging"), lock)
        self.assertEqual(seen[0][:2], ("merge_one", "OMI-2"))
        self.assertIn(("lock_live", "live-OMI-2"), seen[0][2])
        self.assertIn(("unlock", "live-OMI-2"), lock.calls)
        self.assertLess(lock.calls.index(("lock_live", "live-OMI-2")),
                        lock.calls.index(("unlock", "live-OMI-2")))
        self.assertEqual(lock.calls[-1], ("unlock", "merge"))

    def test_taken_live_lock_does_not_stop_the_merge(self):
        # Catches: a taken `live-<key>` lock (a live owner, or a killed command's stale sign) blocking the merge.
        lock = FakeMergeLock(held={"live-OMI-2"})
        stops, seen = self.drain(self.board_with(), lock)
        self.assertEqual(seen[0][:2], ("merge_one", "OMI-2"))
        self.assertIn(("lock_live", "live-OMI-2"), seen[0][2])
        self.assertEqual(lock.calls.count(("unlock", "live-OMI-2")), 0)

    def test_live_lock_is_freed_when_the_queue_done_after_an_infra_merge_raises(self):
        # Catches: the `live-<key>` unlock skipped when the board is down, so the key keeps signing
        # `working` for as long as any task runs though nobody works on it.
        class DownBoard(FakeBoard):
            def queue(self, action, key=None):
                self.calls.append(("queue", action, key))
                if action == "done":
                    raise InfraError("board down")
                if action == "list":
                    return []
                if action == "next":
                    return {"key": "OMI-2"}
                return None

            def call(self, *args):
                self.calls.append(("call", args, None))
                return []

        board = DownBoard(item={"key": "OMI-2", "repo": "sandbox/api", "stage": "waiting", "files": []})
        lock = FakeMergeLock()
        p = pipeline_fake_ports(board=board, merge_lock=lock, state=FakeState())

        def infra_merge_one(p, sq, key):
            raise InfraError("board down")

        with mock.patch.object(merge, "merge_one", infra_merge_one):
            with self.assertRaises(InfraError):
                merge.drain_queue(p, SimpleNamespace(root=Path("/w")))
        self.assertIn(("lock_live", "live-OMI-2"), lock.calls)
        self.assertIn(("unlock", "live-OMI-2"), lock.calls)


class RunFolderInMemory(unittest.TestCase):
    """Cleanup and the requeue note reach the run folder only through `p.runs` (and `p.files` for removal)."""

    def setUp(self):
        self.runs = FakeFiles(runs={"OMI-2": {"acceptance.md": "a", "criteria.md": "c", "report.md": "r",
                                              "scratch.txt": "x", "context/plan/p.md": "p", "summary.md": "s\n"}})
        self.trees = FakeTrees()

    def test_cleanup_removes_all_but_the_kept_files(self):
        # Catches: cleanup removing a kept file (acceptance.md, report.md...), or leaving a temporary one.
        p = pipeline_fake_ports(runs=self.runs, files=self.trees,
                                containers=SimpleNamespace(remove_group=lambda owner: None))
        merge._cleanup(p, None, "OMI-2")
        self.assertEqual(self.trees.removed, [self.runs.path("OMI-2", "context"), self.runs.path("OMI-2", "scratch.txt")])

    def test_cleanup_failure_is_logged_in_summary(self):
        # Catches: a cleanup failure raised as a stop, or logged anywhere but runs/<KEY>/summary.md.
        def remove_group(owner):
            raise InfraError("docker down")
        p = pipeline_fake_ports(runs=self.runs, files=self.trees, containers=SimpleNamespace(remove_group=remove_group))
        merge._cleanup(p, None, "OMI-2", note="at finish")
        self.assertEqual(self.runs.read("OMI-2", "summary.md"),
                         "s\n\n## Cleanup\n\nfailed at finish (clean removes what is left): docker down\n")
        self.assertEqual(self.trees.removed, [])

    def test_cleanup_logs_a_locked_file_and_goes_on(self):
        # Catches: _cleanup raising PermissionError (a file another process holds open) past its
        # InfraError-only catch, killing the merge and the run thread with it.
        class LockedTrees(FakeTrees):
            def remove(self, path):
                raise PermissionError("file locked")
        p = pipeline_fake_ports(runs=self.runs, files=LockedTrees(),
                                containers=SimpleNamespace(remove_group=lambda owner: None))
        merge._cleanup(p, None, "OMI-2")   # must not raise
        self.assertEqual(self.runs.read("OMI-2", "summary.md"),
                         "s\n\n## Cleanup\n\nfailed after the merge (clean removes what is left): file locked\n")

    def test_requeued_merge_is_noted_in_summary(self):
        # Catches: the requeue of an interrupted merge not noted in runs/<KEY>/summary.md.
        class QueueBoard(FakeBoard):
            def queue(self, action, key=None):
                self.calls.append(("queue", action, key))
                return [{"key": "OMI-2", "state": "merging"}] if action == "list" else None

            def call(self, *args):
                return []   # no item at stage merging without a queue row: nothing ownerless to park

        sq = SimpleNamespace(root=PurePosixPath("/w"), label="abcdef123")
        p = pipeline_fake_ports(board=QueueBoard(), containers=FakeContainers(), runs=self.runs)
        self.assertEqual(merge.drain_queue(p, sq), [])
        self.assertEqual(self.runs.read("OMI-2", "summary.md"), "s\n\nrequeued after an interrupted merge\n")


class Merge(PipelineBase):
    def _conflicting_merge_one(self):
        """merge_one that stops every key at a rebase conflict, as the real one does (stage merging, queue done)."""
        def merge_one(p, sq, key):
            p.board.move_stage(key, "merging")
            p.board.queue("done", key)
            merge._set_result(p, key, "conflict", "rebase conflicts")
            return Stop(key, "conflict", "rebase conflicts")
        return merge_one

    def test_merge_queued_on_dirty_host_reports_one_sync_stop(self):
        # Catches: `drain_queue` appending the per-merge `sync` stop and `finish` unpacking it again, so the
        # `merge` recovery (all_merged) reports the same `sync` stop twice.
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        git(self.fake.host, "switch", "-q", "develop")   # the per-merge sync left the host on develop
        self.fake.runs("OMI-3").mkdir(parents=True, exist_ok=True)
        agent = self.fake.agent_writes({"b.go": "package a // manual\n"})
        agent("ignored", ["/runs/OMI-3/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-3")
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")   # dirty at merge time
        state = RunState(self.sq).load("OMI-3")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        RunState(self.sq).save("OMI-3", state)
        self.board.move_stage("OMI-3", "merging")   # a run-owned key its killed run left queued
        self.board.queue("add", "OMI-3")
        stops = merge.merge_queued(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))   # the merge stands
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_interrupted_merge_is_requeued_and_merges(self):
        # Catches: a queue row at `merging` from a killed drainer blocking every later merge forever.
        runs_dir = self._queued_at_merging("OMI-2")
        # publish the branch the way a finished engineer run did (collect's finish job), on the host repo
        agent = self.fake.agent_writes({"a.go": "package a // interrupted\n"})
        cwd = self.fake.host
        argv = ["/runs/OMI-2/task.md", "/opt/omi/engineer"]
        agent("ignored", argv, cwd)
        # push task branch to hub bare, as finish does
        git(cwd, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}", "HEAD:refs/heads/task/OMI-2")
        state = RunState(self.sq).load("OMI-2")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        RunState(self.sq).save("OMI-2", state)
        code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual(code, 0, err + out)
        self.assertTrue(out.strip().startswith("OMI-2 merged: "), out)
        self.assertIn("requeued after an interrupted merge",
                      (runs_dir / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        self.assertEqual(self.board.queue("list"), [])

    def test_lock_held_by_a_live_drainer_blocks_drain(self):
        # Catches: two live drainers merging at once, or one reclaiming a row the other still owns.
        try:
            import fcntl
            def _lock(fd):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:  # pragma: no cover - Windows test env
            import msvcrt
            def _lock(fd):
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        self._queued_at_merging("OMI-2")
        path = self.sq.root / ".omi" / "squad" / "merge.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        other = open(path, "a+", encoding="utf-8")
        try:
            _lock(other.fileno())
            inode_before = path.stat().st_ino
            self.assertEqual(merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq), [])
            self.assertEqual(self.board.queue("list"), [{"position": 1, "key": "OMI-2", "state": "merging"}])
            # While the other handle holds it, a second drain attempt must not create/replace the lock file
            # or merge anything; after release the same drain (with the row still merging) requeues it.
            self.assertEqual(path.stat().st_ino, inode_before)
        finally:
            other.close()
        # Released: drain now takes the lock, requeues the stale row and merges it -- proves the block above
        # was the lock, not the queue being stuck.
        agent = self.fake.agent_writes({"a.go": "package a // interrupted\n"})
        agent("ignored", ["/runs/OMI-2/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-2")
        stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])

    def test_interrupted_merge_with_stale_gate_slot_still_merges(self):
        # Catches: a drainer killed inside merge_one leaving gate-1.lock naming the key at stage merging,
        # and the requeued merge_one waiting forever in slots.claim with gate_slots=1 (no live holder).
        import dataclasses as _dc
        import threading
        runs_dir = self._queued_at_merging("OMI-2")
        agent = self.fake.agent_writes({"a.go": "package a // interrupted\n"})
        agent("ignored", ["/runs/OMI-2/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-2")
        state = RunState(self.sq).load("OMI-2")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        RunState(self.sq).save("OMI-2", state)
        gate_lock = self.sq.root / ".omi" / "squad" / "slots" / "gate-1.lock"
        gate_lock.parent.mkdir(parents=True, exist_ok=True)
        gate_lock.write_text("OMI-2", encoding="utf-8")
        sq = _dc.replace(self.sq, gate_slots=1, max_parallel=1)
        from omi_squad.agents.use_cases import slots as _slots
        result = {}

        def drain():
            try:
                result["stops"] = merge.drain_queue(wiring.pipeline_ports(sq, self.board), sq)
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                result["error"] = exc

        with mock.patch.object(_slots, "POLL_SECONDS", 0.05):
            worker = threading.Thread(target=drain, daemon=True)
            worker.start()
            worker.join(timeout=20)
        self.assertFalse(worker.is_alive(),
                         "drain_queue hung on the stale gate-1.lock of a killed merge_one")
        self.assertNotIn("error", result, repr(result.get("error")))
        self.assertEqual(self.kinds(result["stops"]), [("OMI-2", "merged")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        self.assertFalse(gate_lock.exists())

    def test_requeued_row_whose_rebase_conflicts_parks(self):
        # Catches: a requeued dead-drainer row whose rebase conflicts left at stage merging
        # with no queue row, blocking every later `finish` cleanup; it parks via `_stop`
        # like a hand-queued one.
        self._queued_at_merging("OMI-2")

        def conflict(p, sq, key):
            p.board.move_stage(key, "merging")
            p.board.queue("done", key)
            merge._set_result(p, key, "conflict", "rebase conflicts")
            return Stop(key, "conflict", "rebase conflicts")

        with mock.patch.object(merge, "merge_one", conflict):
            stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(self.kinds(stops), [("OMI-2", "conflict")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertEqual(self.board.queue("list"), [])
        self.assertIn("requeued after an interrupted merge",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_requeued_row_whose_owner_is_alive_does_not_park(self):
        # Catches: a requeued key parked (and reported to main) while the run that owns it is
        # still alive in `_merge` and will handle its own conflict: main's `fix` would resume
        # the same engineer session the owner resumes. The fake merge_one releases the owner
        # lock before returning, as a live owner's `_merge` does once it reads merge_result;
        # the owner-liveness probe must happen before merge_one runs, while no merge_result
        # is set yet and the owner still holds its lock.
        self._queued_at_merging("OMI-2")
        # This test process holds OMI-2's owner lock, standing in for the live owner run in `_merge`.
        handle, taken = MergeLock(self.sq).lock("owner-OMI-2")
        self.assertTrue(taken)

        def conflict(p, sq, key):
            p.board.move_stage(key, "merging")
            p.board.queue("done", key)
            merge._set_result(p, key, "conflict", "rebase conflicts")
            state = RunState(self.sq).load(key)   # the owner reads the result, marks it read
            state["merge_result"]["read"] = True
            RunState(self.sq).save(key, state)
            MergeLock(self.sq).unlock(handle)   # and releases its lock
            return Stop(key, "conflict", "rebase conflicts")

        with mock.patch.object(merge, "merge_one", conflict):
            stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(self.kinds(stops), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")   # untouched: the owner handles it
        state = RunState(self.sq).load("OMI-2")
        self.assertNotIn("last_stop", state)
        self.assertEqual(state["merge_result"]["kind"], "conflict")   # left for the owner's `_merge` loop
        self.assertEqual(self.board.queue("list"), [])

    def _left_at_merging(self, key="OMI-2", **result):
        """`key` at stage merging with no queue row and the given merge_result, as a drainer left it for an
        owner run that died before reading it."""
        self.board.move_stage(key, "merging")
        state = RunState(self.sq).load(key)
        state["merge_result"] = {"kind": "conflict", "detail": "rebase conflicts", **result}
        RunState(self.sq).save(key, state)

    def test_queued_row_of_a_dead_owner_merges_signed_and_parks_its_conflict(self):
        # Catches: a run killed while its row was still `queued` (stage `merging`, not
        # `waiting`, so not hand-queued) merging unsigned, so its old sign read stopped
        # while `merge` merged it. With the owner lock free the drainer signs it for the
        # merge, and its failed merge parks as a requeued dead-drainer's does.
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "summary.md").write_text("# OMI-2 summary\n", encoding="utf-8")
        self.board.move_stage("OMI-2", "merging")
        self.board.queue("add", "OMI-2")   # still `queued`: its owner died before any drainer popped it
        signed = []

        def conflict(p, sq, key):
            for _ in range(40):   # the sign lands on the writer thread, shortly after the lock
                if p.board.call("live", "list").get(key, {}).get("state") == "working":
                    signed.append(True)
                    break
                time.sleep(0.05)
            p.board.move_stage(key, "merging")
            p.board.queue("done", key)
            merge._set_result(p, key, "conflict", "rebase conflicts")
            return Stop(key, "conflict", "rebase conflicts")

        with mock.patch.object(merge, "merge_one", conflict):
            stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(signed, [True])   # signed while it merged, never stopped-looking
        self.assertEqual(self.kinds(stops), [("OMI-2", "conflict")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertEqual(self.board.queue("list"), [])
        self.assertEqual(self.board.call("live", "list"), {})   # the drainer's live lock freed its sign

    def test_conflict_for_an_owner_that_died_after_queueing_parks_at_the_end_of_the_drain(self):
        # Catches: an owner run killed after `queue add`: the drainer's conflict lands in state.json with no
        # reader and the key stays at stage merging forever (F-84).
        self.board.move_stage("OMI-2", "merging")
        self.board.queue("add", "OMI-2")   # its owner queued it, then died: nobody holds owner-OMI-2.lock
        with mock.patch.object(merge, "merge_one", self._conflicting_merge_one()):
            stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual([(s.key, s.kind, s.detail) for s in stops], [("OMI-2", "conflict", "rebase conflicts")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))

    def test_unread_failed_result_left_by_an_earlier_process_parks_at_the_next_drain(self):
        # Catches: a failed merge_result an earlier drainer wrote for a dead owner never parked by later drains.
        self._left_at_merging(kind="gate_fail", detail="The gate failed")
        stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual([(s.key, s.kind, s.detail) for s in stops], [("OMI-2", "gate_fail", "The gate failed")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "gate_fail"))

    def test_unread_failed_result_of_a_live_owner_is_left_alone(self):
        # Catches: the drain parking a key whose owner is still in `_merge` and will read its result.
        self._left_at_merging()
        handle, taken = MergeLock(self.sq).lock("owner-OMI-2")
        self.assertTrue(taken)
        try:
            stops = merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq)
        finally:
            MergeLock(self.sq).unlock(handle)
        self.assertEqual(stops, [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        self.assertNotIn("last_stop", RunState(self.sq).load("OMI-2"))

    def test_read_failed_result_is_left_alone(self):
        # Catches: the drain parking a key whose owner already read its result and is in its fix round.
        self._left_at_merging(read=True)
        self.assertEqual(merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        self.assertNotIn("last_stop", RunState(self.sq).load("OMI-2"))

    def test_merged_result_is_never_parked(self):
        # Catches: the ownerless-result sweep parking a key whose merge landed.
        self._left_at_merging(kind="merged", detail="abc")
        self.assertEqual(merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        self.assertNotIn("last_stop", RunState(self.sq).load("OMI-2"))

    def test_owner_marks_its_result_read(self):
        # Catches: a live owner's result looking ownerless once it releases owner-<key>.lock.
        self.board.move_stage("OMI-2", "gate")
        with mock.patch.object(merge, "merge_one", self._conflicting_merge_one()):
            merge._merge(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-2")
        self.assertTrue(RunState(self.sq).load("OMI-2")["merge_result"]["read"])
        self.assertEqual(merge.drain_queue(wiring.pipeline_ports(self.sq, self.board), self.sq), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")

    def test_waiting_item_queued_and_merged_as_is(self):
        # Catches: a waiting item merged by hand (`queue add` + `merge`) left out of done.
        self._findings_stop()
        self.board.queue("add", "OMI-3")
        code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_waiting_item_queued_whose_re_gate_fails_parks(self):
        # Catches: a hand-queued item whose re-gate fails left at stage merging with no pipeline behind it.
        self._findings_stop()
        self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})   # develop moved: merge re-gates
        self.fake.verify_plan.write_text("1")
        self.board.queue("add", "OMI-3")
        code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual(code, 10, err)
        self.assertTrue(out.strip().startswith("OMI-3 gate_fail: The gate failed"), out)
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "gate_fail"))
        self.assertEqual(self.board.queue("list"), [])
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        # Its fix is a failed round, like a gate failure inside a pipeline: it counts toward max_attempts.
        attempts = state["attempts"]
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("fix the test\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        stops = run(self.ports(), self.sq, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertEqual(RunState(self.sq).load("OMI-3")["attempts"], attempts + 1)

    def test_real_merge_conflict_parks_with_path_and_develop_log(self):
        # Catches: the real rebase-conflict branch of merge_one (only scripted conflicts elsewhere)
        # parking without the conflicting path or develop's new commits named for the engineer.
        self._findings_stop()   # OMI-3's branch changes shared.go
        self.fake.push_to_develop({"shared.go": "package a // elsewhere\n"})   # same file: conflict
        self.board.queue("add", "OMI-3")
        code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual(code, 10, err + out)
        self.assertTrue(out.strip().startswith("OMI-3 conflict:"), out)
        self.assertIn("shared.go", out)
        self.assertIn("feat: elsewhere", out)
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual(state["merge_result"]["kind"], "conflict")
        self.assertIn("shared.go", state["merge_result"]["detail"])
        self.assertEqual((state.get("stage_before_wait"), state.get("last_stop")), ("merging", "conflict"))
        self.assertEqual(self.board.queue("list"), [])
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def test_before_sha_read_after_the_re_gate_excludes_develops_new_commit(self):
        # Catches: before_sha read before the re-gate, so develop's commit that landed during it
        # sits inside <before>..<develop_sha> as if this task had made it (quality diffs the range).
        self._findings_stop()
        self.fake.push_to_develop({"other.go": "package a // elsewhere\n"})   # merge_one re-gates
        seen = {}
        real_gate = merge.gate

        def gate(p, sq, key):
            # Develop moves while this re-gate runs (another task merges): the range read after
            # the re-gate must start at the new tip, not at the tip before it.
            self.fake.push_to_develop({"third.go": "package a // third\n"})
            seen["after"] = git(self.fake.hub(), "rev-parse", "develop")
            return real_gate(p, sq, key)

        with mock.patch.object(merge, "gate", gate):
            self.board.queue("add", "OMI-3")
            code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual(code, 0, err + out)
        before = RunState(self.sq).load("OMI-3")["merge_result"]["before_sha"]
        self.assertEqual(before, seen["after"])

    def test_live_run_parks_a_hand_queued_item_it_drains(self):
        # Catches: a hand-queued waiting item drained by a live run's `_merge` left at stage merging, no stop recorded.
        self._findings_stop()
        self.board.queue("add", "OMI-3")
        with mock.patch.object(merge, "merge_one", self._conflicting_merge_one()):
            result = merge._merge(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-2")
        self.assertEqual(result["kind"], "conflict")
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")   # its run sends it back to the engineer
        self.assertNotIn("last_stop", RunState(self.sq).load("OMI-2"))

    def test_hand_queued_item_requeued_after_a_lost_race_still_parks(self):
        # Catches: a hand-queued key requeued after a failed fast-forward, at stage merging on its next pop,
        # losing its hand-queued flag and so left at merging with no stop printed.
        self._findings_stop()
        self.board.queue("add", "OMI-3")
        conflict, calls = self._conflicting_merge_one(), []

        def merge_one(p, sq, key):
            calls.append(key)
            if len(calls) == 1:   # develop moved since the rebase: merge_one requeues, as the real one does
                p.board.move_stage(key, "merging")
                p.board.queue("requeue", key)
                return None
            return conflict(p, sq, key)

        with mock.patch.object(merge, "merge_one", merge_one):
            stops = merge.merge_queued(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(calls, ["OMI-3", "OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "conflict")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = RunState(self.sq).load("OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertFalse(state.get("hand_queued"))

    def test_run_merge_ignores_a_stale_hand_queued_flag(self):
        # Catches: a `hand_queued` flag left by a killed `merge` making a run's own key look hand-queued, so its
        # conflict parks it at waiting instead of going back to its engineer.
        self.board.move_stage("OMI-2", "gate")
        state = RunState(self.sq).load("OMI-2")
        state["hand_queued"] = True
        RunState(self.sq).save("OMI-2", state)
        with mock.patch.object(merge, "merge_one", self._conflicting_merge_one()):
            result = merge._merge(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-2")
        self.assertEqual(result["kind"], "conflict")   # the run's fix round reads this and resumes the engineer
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        state = RunState(self.sq).load("OMI-2")
        self.assertNotIn("last_stop", state)
        self.assertNotIn("hand_queued", state)

    def test_merge_leaves_a_key_not_queued_from_waiting_to_its_pipeline(self):
        # Catches: `merge` parking or printing a key a concurrent `run` queued, which that run sends back to its engineer.
        self.board.move_stage("OMI-2", "gate")
        self.board.queue("add", "OMI-2")
        handle, taken = MergeLock(self.sq).lock("owner-OMI-2")   # the concurrent run, alive in `_merge`
        self.assertTrue(taken)
        try:
            with mock.patch.object(merge, "merge_one", self._conflicting_merge_one()):
                stops = merge.merge_queued(wiring.pipeline_ports(self.sq, self.board), self.sq)
        finally:
            MergeLock(self.sq).unlock(handle)
        self.assertEqual(self.kinds(stops), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        self.assertNotIn("last_stop", RunState(self.sq).load("OMI-2"))

    def test_merge_reports_a_run_owned_key_left_queued_by_a_killed_run(self):
        # Catches: `merge` (the recovery command) merging a run-owned key a killed run left queued but
        # reporting nothing for it, because no live run will ever read its merge_result.
        self._parked_a_and_b()
        self.board.move_stage("OMI-3", "merging")   # its run queued it, then died before merging
        self.board.queue("add", "OMI-3")
        stops = merge.merge_queued(wiring.pipeline_ports(self.sq, self.board), self.sq)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")
        self.assertEqual(self.board.queue("list"), [])

    def test_cleanup_keeps_quality_reports(self):
        # Catches: cleanup deleting a finished item's acceptance.md/criteria.md, so `accept`/`require_accepted`
        # lose the report the release gate needs.
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "acceptance.md").write_text("develop: x\n", encoding="utf-8")
        (runs_dir / "criteria.md").write_text("- OMI-1.1: works\n", encoding="utf-8")
        (runs_dir / "scratch.txt").write_text("x\n", encoding="utf-8")
        merge._cleanup(wiring.pipeline_ports(self.sq, self.board), self.sq, "OMI-2")
        self.assertTrue((runs_dir / "acceptance.md").exists())
        self.assertTrue((runs_dir / "criteria.md").exists())
        self.assertFalse((runs_dir / "scratch.txt").exists())

    def test_cleanup_tolerates_a_concurrent_cleanup(self):
        # Catches: two `_cleanup` calls on one key racing (a merge sets `done`, then `finish` cleans the same
        # key) where the second loses the unlink/rmtree race and errors. The run folder's names are listed,
        # then deleted before the removal (F-63), with two that never existed.
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "sub").mkdir(exist_ok=True)
        (runs_dir / "sub" / "x.md").write_text("x\n", encoding="utf-8")
        (runs_dir / "run-1.json").write_text("{}\n", encoding="utf-8")
        p = wiring.pipeline_ports(self.sq, self.board)

        class StaleRuns:
            """The real run files, whose `names` lists entries a concurrent cleanup already deleted."""

            def __getattr__(self, name):
                return getattr(p.runs, name)

            def names(self, key, pattern):
                listed = p.runs.names(key, pattern)
                shutil.rmtree(runs_dir / "sub", ignore_errors=True)
                (runs_dir / "run-1.json").unlink(missing_ok=True)
                return [*listed, "phantom-dir", "phantom-file"]

        merge._cleanup(dataclasses.replace(p, runs=StaleRuns()), self.sq, "OMI-2")   # must not raise on the vanished paths
        self.assertFalse((runs_dir / "sub").exists())
        self.assertFalse((runs_dir / "run-1.json").exists())

if __name__ == "__main__":
    unittest.main()
