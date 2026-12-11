"""run/fix pipeline end to end on the fake Docker: gate, review, merge queue, fix rounds, cleanup, exit codes."""
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_squad import FakeSquad, add_account, result_json
from helpers import STREAM_LIMIT
from helpers import git, run_cli
from omi_squad import hub, pipeline, release, runs
from omi_squad.shared.adapters.docker import cli as docker_cli
from omi_squad.shared.adapters.docker import images as docker_images
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain import naming as docker_naming
from omi_squad.shared.domain.errors import InfraError

HUB_LOG = ("log", "--format=%s", "develop")


class PipelineBase(unittest.TestCase):
    plan = "plan-two-tasks.md"
    squad = None

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name), plan=self.plan, squad=self.squad).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq
        self._poll = mock.patch.object(pipeline, "POLL_SECONDS", 0.05)
        self._poll.start()

    def tearDown(self):
        self._poll.stop()
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def kinds(self, stops):
        return [(s.key, s.kind) for s in stops]

    def _infra_at_gate(self, key="OMI-2"):
        def broken(sq, board, key):
            board.move_stage(key, "gate")
            raise InfraError("slot gone")

        with mock.patch.object(pipeline, "gate", broken):
            self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, [key])), [(key, "infra")])
        self.assertEqual(self.board.show(key)["stage"], "waiting")


class LowRisk(PipelineBase):
    def test_low_risk_task_merges(self):
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        item = self.board.show("OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertEqual(self.board.queue("list"), [])
        self.assertNotIn("task/OMI-2", git(self.fake.hub(), "branch"))
        runs_dir = self.fake.runs("OMI-2")
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertIn("verify ran", (runs_dir / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(self.fake.stop_alls, [1])        # idle: every container stopped
        self.assertEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))
        transcript_rm = [argv for argv in self.fake.docker.named("run") if "s-1.jsonl" in " ".join(argv)]
        self.assertTrue(transcript_rm)
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])   # low risk: no reviewer

    def test_merge_records_before_sha(self):
        # Catches (fix-2 #1): develop's sha before the ff read by exec'ing the already-stopped gate
        # container, so before_sha was always None and quality kept the sha^..sha fallback.
        before = git(self.fake.hub(), "rev-parse", "develop")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        result = runs.load_state(self.sq.root, "OMI-2")["merge_result"]
        self.assertEqual(result["kind"], "merged")
        self.assertEqual(len(result.get("before_sha", "")), 40)
        self.assertEqual(result["before_sha"], before)
        # The read must not go through the stopped gate container's exec_ (the fake docker runs git
        # regardless of stopped state, so assert the call never happened on that container).
        gate = docker_naming.container_name(self.sq, "OMI-2", "gate")
        self.assertFalse(any(slot == gate and argv[:3] == ["git", "-C", f"/hub/{hub.hub_path(self.sq.root, 'sandbox/api').name}"]
                             for slot, argv in self.fake.calls))

    def test_merge_without_before_sha_still_merges(self):
        # Catches (fix-1 #1): a failed hub rev-parse raising out of merge_one instead of falling back to
        # before_sha=None (quality then uses its sha^..sha fallback, as before the Git adapter).
        from omi_squad.shared.adapters.git import Git as RealGit

        real_run, sq = RealGit.run, self.sq

        def run(_git, repo, *args, check=True):
            if args[:2] == ("rev-parse", f"refs/heads/{sq.base_branch}"):
                return real_run(_git, "/nonexistent", *args, check=check)
            return real_run(_git, repo, *args, check=check)

        with mock.patch.object(pipeline.Git, "run", run):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        result = runs.load_state(self.sq.root, "OMI-2")["merge_result"]
        self.assertEqual(result["kind"], "merged")
        self.assertNotIn("before_sha", result)

    def test_host_follows_each_merge_while_another_run_is_active(self):
        # Catches: the host's develop lagging every merge while runs overlap, because `_finish` syncs it only
        # when nothing is active (the local repo ended two merges behind the hub on 2026-12-11).
        self.board.move_stage("OMI-3", "running")   # another run (its own process) is still going
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "running")   # B untouched, still active
        self.assertEqual(self.fake.stop_alls, [])       # the idle step did not run: the merge itself synced
        self.assertEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_dirty_host_gets_a_sync_stop_and_the_merge_stands(self):
        # Catches: a per-merge sync refused by a dirty host being lost (no sync stop for main) while another
        # run is active, or the refusal undoing a merge that already landed on the hub.
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")
        self.board.move_stage("OMI-3", "running")   # another run, so `_finish`'s idle sync does not run either
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))   # the merge stands
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("done", "done"))
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["merge_result"]["kind"], "merged")
        self.assertNotEqual(git(self.fake.host, "rev-parse", "develop"), git(self.fake.hub(), "rev-parse", "develop"))

    def test_dirty_host_alone_gets_one_sync_stop(self):
        # Catches: with nothing else active, the idle `hub.sync` loop adding a second `sync` stop for the same
        # repo and error on top of the per-merge one.
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))   # the merge stands

    def test_merge_queued_on_dirty_host_reports_one_sync_stop(self):
        # Catches: `drain_queue` appending the per-merge `sync` stop and `_finish` unpacking it again, so the
        # `merge` recovery (all_merged) reports the same `sync` stop twice.
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        git(self.fake.host, "switch", "-q", "develop")   # the per-merge sync left the host on develop
        self.fake.runs("OMI-3").mkdir(parents=True, exist_ok=True)
        agent = self.fake.agent_writes({"b.go": "package a // manual\n"})
        agent("ignored", ["/runs/OMI-3/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-3")
        (self.fake.host / "a.go").write_text("package b // dirty\n", encoding="utf-8")   # dirty at merge time
        state = runs.load_state(self.sq.root, "OMI-3")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        runs.save_state(self.sq.root, "OMI-3", state)
        self.board.move_stage("OMI-3", "merging")   # a run-owned key its killed run left queued
        self.board.queue("add", "OMI-3")
        stops = pipeline.merge_queued(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged"), ("sandbox/api", "sync")])
        self.assertIn("uncommitted changes", stops[1].detail)
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))   # the merge stands
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_fail_resends_then_passes(self):
        self.fake.verify_plan.write_text("1")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        engineer = self.fake.harness_argvs()
        self.assertEqual(len(engineer), 2)
        self.assertIn("--resume", engineer[1])
        message = [a for a in engineer[1] if "gate-fail-1.md" in a]
        self.assertTrue(message)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)

    def test_scope_stop_then_gate_after_files_extended_merges(self):
        # Catches: a change outside Files costing the engineer a round (or being told to undo a needed file),
        # instead of stopping for main with attempts unchanged; and `gate` not continuing after Files grow.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a\n"},
                                                  rulings=["Ruling: needed extra.go — the reviewer asked for it — none",
                                                            "Ruling: unrelated to the task — none"])
        self.fake.verify_plan.write_text("0")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "scope")])
        self.assertIn("extra.go", stops[0].detail)
        self.assertIn("engineer's reason:", stops[0].detail)
        self.assertIn("needed extra.go", stops[0].detail)
        self.assertNotIn("unrelated to the task", stops[0].detail)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)   # no round spent
        self.assertEqual(len(self.fake.harness_argvs()), 1)                       # no fix round ran
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertTrue(pipeline.needs_main(stops[0]))
        # Main extends the task's Files in the plan, approves and re-imports, then `gate` continues to merge.
        plan = self.sq.root / "docs" / "plans" / "p.md"
        text = plan.read_text(encoding="utf-8")
        plan.write_text(text.replace("- Create: `a.go`", "- Create: `a.go`\n- Modify: `extra.go`", 1), encoding="utf-8")
        self.board.call("doc", "approve", "docs/plans/p.md", "--repo", "sandbox/api")
        self.board.call("import-plan", "docs/plans/p.md", "--repo", "sandbox/api")
        self.assertIn("extra.go", [f["path"] for f in self.board.show("OMI-2")["files"]])
        # On the second gate pass the fix history still shows the parked item (waiting); gate must continue.
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 1)

    def test_scope_stop_without_reason_says_none(self):
        # Catches: a scope stop with no engineer ruling claiming a reason it never gave.
        self.fake.agent = self.fake.agent_writes({"a.go": "x\n", "extra.go": "package a\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "scope")])
        self.assertIn("extra.go; engineer's reason: none", stops[0].detail)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 1)

    def test_manual_gate_after_infra_continues_to_merge(self):
        # Catches: a passing `gate` leaving the item in stage gate, which no command resumes (OMI-8).
        self._infra_at_gate()
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(len(self.fake.harness_argvs()), 1)   # no second dispatch

    def test_manual_gate_on_blocked_item_does_not_merge(self):
        # Catches: `gate` merging an item that waits for main's answer.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_manual_gate_brings_slots_up_first(self):
        # Catches: `gate` failing after a run stopped the slots.
        self._infra_at_gate()
        seen, real_gate = [], pipeline.gate

        def gate(sq, board, key):
            seen.append(len(self.fake.ups))
            return real_gate(sq, board, key)

        before = len(self.fake.ups)
        with mock.patch.object(pipeline, "gate", gate):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, seen[0]), (0, before + 1), err)

    def test_manual_gate_fail_ends_with_the_idle_step(self):
        # Catches: `gate` skipping run/merge's idle step, so slots it started are never stopped.
        self._infra_at_gate()
        self.fake.verify_plan.write_text("1")
        seen = []
        with mock.patch.object(pipeline, "_finish", lambda sq, board, result: seen.append(result) or result):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, seen), (10, [[]]), err)

    def test_gate_json_stops_have_no_sync_key(self):
        # Catches: `gate --json` building stop dicts with vars(s), so a Stop's riding `sync` field leaks a
        # `"sync": null` key (or a nested Stop that cannot serialize) into the JSON output.
        import json
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        # A dead-drainer row at merging, so `gate`'s idle drain produces one stop to check
        # the keys of (its rebase conflicts, via the mocked merge_one below).
        self._queued_at_merging("OMI-3")

        def conflict(sq, board, key):
            if key == "OMI-3":
                board.move_stage(key, "merging")
                board.queue("done", key)
                pipeline._set_result(sq, key, "conflict", "rebase conflicts")
                return pipeline.Stop(key, "conflict", "rebase conflicts")
            return pipeline.Stop(key, "merged", "deadbeef")

        with mock.patch.object(pipeline, "merge_one", conflict):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2", "--json")
        self.assertEqual(code, 10, err + out)
        data = json.loads(out)
        self.assertEqual(set(data), {"key", "ok", "detail", "stops"})
        self.assertEqual(len(data["stops"]), 1)
        self.assertEqual(set(data["stops"][0]), {"key", "kind", "detail"})
        self.assertEqual(data["stops"][0]["key"], "OMI-3")
        self.assertEqual(data["stops"][0]["kind"], "conflict")

    def test_manual_gate_keeps_a_blocked_item_blocked(self):
        # Catches: a manual gate on a blocked item clearing `blocked`, so main's open question is lost.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, out.strip()), (0, "OMI-2 gate ok"), err)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("waiting", "blocked"))

    def test_manual_gate_infra_error_restores_the_item(self):
        # Catches: an InfraError in a manual gate leaving a blocked item moved off `blocked`.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")

        def broken(sq, board, key):
            board.move_stage(key, "review")
            board.move_status(key, "todo")
            raise InfraError("slot gone")

        with mock.patch.object(pipeline, "gate", broken):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 3, err)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("waiting", "blocked"))

    def test_manual_gate_fail_with_nothing_active_stops_slots(self):
        # Catches: `gate` leaving the slots it started running when no task is active.
        self._infra_at_gate()
        self.board.move_status("OMI-2", "blocked")
        self.fake.verify_plan.write_text("1")
        stops = len(self.fake.stop_alls)   # the parked infra stop already stopped them once
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertEqual(self.fake.stop_alls[stops:], [1])   # idle again: stopped, the group kept

    def _queued_at_merging(self, key="OMI-2"):
        """A published branch on the hub and a queue row left at merging, as a killed drainer left it."""
        runs_dir = self.fake.runs(key)
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "summary.md").write_text(f"# {key} summary\n", encoding="utf-8")
        self.board.move_stage(key, "merging")
        self.board.queue("add", key)
        popped = self.board.queue("next")
        assert popped == {"key": key}, popped
        assert self.board.queue("list") == [{"position": 1, "key": key, "state": "merging"}]
        return runs_dir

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
        state = runs.load_state(self.sq.root, "OMI-2")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        runs.save_state(self.sq.root, "OMI-2", state)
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
            self.assertEqual(pipeline.drain_queue(self.sq, self.board), [])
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
        stops = pipeline.drain_queue(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])

    def test_interrupted_merge_with_stale_gate_slot_still_merges(self):
        # Catches: a drainer killed inside merge_one leaving gate-1.lock naming the key at stage merging
        # (an active stage, so slots._stale never frees it) and the requeued merge_one waiting forever in
        # slots.claim with gate_slots=1.
        import dataclasses as _dc
        import threading
        runs_dir = self._queued_at_merging("OMI-2")
        agent = self.fake.agent_writes({"a.go": "package a // interrupted\n"})
        agent("ignored", ["/runs/OMI-2/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-2")
        state = runs.load_state(self.sq.root, "OMI-2")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        runs.save_state(self.sq.root, "OMI-2", state)
        gate_lock = self.sq.root / ".omi" / "squad" / "slots" / "gate-1.lock"
        gate_lock.parent.mkdir(parents=True, exist_ok=True)
        gate_lock.write_text("OMI-2", encoding="utf-8")
        sq = _dc.replace(self.sq, gate_slots=1, max_parallel=1)
        from omi_squad import slots as _slots
        result = {}

        def drain():
            try:
                result["stops"] = pipeline.drain_queue(sq, self.board)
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

    def test_gate_on_queued_item_refuses_without_starting_a_container(self):
        # Catches: `gate` spending a gate and a review on an item the merge queue already owns.
        self._queued_at_merging("OMI-2")
        ups_before, calls_before = len(self.fake.ups), list(self.fake.calls)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 1, err + out)
        self.assertIn("OMI-2 is in the merge queue: run merge", err + out)
        self.assertEqual(len(self.fake.ups), ups_before)
        self.assertEqual(self.fake.calls, calls_before)
        self.assertEqual(self.fake.harness_argvs(), [])

    def test_requeued_row_whose_rebase_conflicts_parks(self):
        # Catches: a requeued dead-drainer row whose rebase conflicts left at stage merging
        # with no queue row, blocking every later `_finish` cleanup; it parks via `_stop`
        # like a hand-queued one.
        self._queued_at_merging("OMI-2")

        def conflict(sq, board, key):
            board.move_stage(key, "merging")
            board.queue("done", key)
            pipeline._set_result(sq, key, "conflict", "rebase conflicts")
            return pipeline.Stop(key, "conflict", "rebase conflicts")

        with mock.patch.object(pipeline, "merge_one", conflict):
            stops = pipeline.drain_queue(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [("OMI-2", "conflict")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        state = runs.load_state(self.sq.root, "OMI-2")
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
        handle, taken = pipeline._os_lock(self.sq, "owner-OMI-2")
        self.assertTrue(taken)

        def conflict(sq, board, key):
            board.move_stage(key, "merging")
            board.queue("done", key)
            pipeline._set_result(sq, key, "conflict", "rebase conflicts")
            pipeline._os_unlock(handle)   # the owner sees the result and releases its lock
            return pipeline.Stop(key, "conflict", "rebase conflicts")

        with mock.patch.object(pipeline, "merge_one", conflict):
            stops = pipeline.drain_queue(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")   # untouched: the owner handles it
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertNotIn("last_stop", state)
        self.assertEqual(state["merge_result"]["kind"], "conflict")   # left for the owner's `_merge` loop
        self.assertEqual(self.board.queue("list"), [])

    def test_manual_gate_fail_still_reports(self):
        self._infra_at_gate()
        self.fake.verify_plan.write_text("1")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 10, err)
        self.assertTrue(out.startswith("OMI-2 gate FAIL"), out)
        self.assertNotIn("feat: OMI-2", git(self.fake.hub(), *HUB_LOG))

    def test_cli_gate_prints_stop_lines_as_they_happen(self):
        # Catches: `gate` recovery holding its stop lines until the end, unlike `run` and `fix`.
        from omi_squad import cli
        self._infra_at_gate()
        printed = []
        real = cli._print_stop
        with mock.patch.object(cli, "_print_stop", lambda stop: printed.append(stop.key) or real(stop)):
            code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual((code, printed), (0, ["OMI-2"]), err)
        self.assertEqual(out.strip(), f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}")

    def test_needs_decision_stops(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual([(s.kind, s.detail) for s in stops], [("needs_decision", "which table?")])
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))
        self.assertEqual(self.fake.stop_alls, [1])          # idle: stopped (the waiting task keeps its group)

    def test_fix_after_decision_does_not_count(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="which table?")
        pipeline.run(self.sq, self.board, ["OMI-2"])
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("use orders\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)   # an answer is not a failed round

    def _sequence_agent(self, first, rest):
        """The first engineer call runs `first`; every later one runs `rest`."""
        calls = []

        def agent(slot, argv, cwd):
            calls.append(argv)
            return (first if len(calls) == 1 else rest)(slot, argv, cwd)
        return agent, calls

    def test_missing_report_nudged_once_then_merges(self):
        # Catches: an engineer ending without a valid report being stopped for main at once, instead of one free
        # nudge to write it; or the nudge counting as an attempt.
        agent, calls = self._sequence_agent(
            self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None),
            self.fake.agent_writes({"a.go": "package a // mine\n"}))
        self.fake.agent = agent
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)   # the nudge is not an attempt
        self.assertEqual(len(self.fake.harness_argvs()), 2)                       # dispatch + one resume
        # The merge cleanup removes report-nudge.md (only report/review/summary/state stay); the resume's
        # argv names it and summary.md records the nudge.
        self.assertIn("/runs/OMI-2/report-nudge.md", " ".join(self.fake.harness_argvs()[1]))
        self.assertIn("report nudge", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_missing_report_twice_blocks_after_one_nudge(self):
        # Catches: a second missing report being nudged again (or counting), instead of the blocked stop for main.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None)
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual([(s.key, s.kind, s.detail) for s in stops],
                         [("OMI-2", "blocked", "engineer wrote no valid report.md")])
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)
        self.assertEqual(len(self.fake.harness_argvs()), 2)   # exactly one resume (the nudge)
        self.assertTrue((self.fake.runs("OMI-2") / "report-nudge.md").exists())

    def test_missing_report_after_fix_round_nudged_once(self):
        # Catches: a fix round ending without a report skipping the nudge (only the dispatch path nudging).
        self.fake.verify_plan.write_text("1")   # the gate fails once: a fix round runs
        # dispatch ok -> gate fail -> fix1 no report -> nudge writes valid -> gate ok -> merge
        rest = self.fake.agent_writes({"a.go": "package a // nudged\n"})
        seen = []

        def seq(slot, argv, cwd):
            seen.append(argv)
            if len(seen) == 1:
                return self.fake.agent_writes({"a.go": "package a // mine\n"})(slot, argv, cwd)
            if len(seen) == 2:
                return self.fake.agent_writes({"a.go": "package a // mine\n"}, status=None)(slot, argv, cwd)
            return rest(slot, argv, cwd)
        self.fake.agent = seq
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)   # the gate-fail round counts; the nudge does not
        self.assertEqual(len(self.fake.harness_argvs()), 3)
        self.assertIn("report nudge", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_fix_infra_failure_is_not_counted(self):
        # Catches: a fix round that fails on infrastructure (provider/Docker down) spending one of max_attempts.
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        state = runs.load_state(self.sq.root, "OMI-2")
        state["attempts"] = 1
        state["last_stop"] = "findings"
        runs.save_state(self.sq.root, "OMI-2", state)
        self.fake.agent = lambda slot, argv, cwd: result_json(session="s-1", ok=False)
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)

    def test_fix_infra_error_raised_is_not_counted(self):
        # Catches: a counted fix round whose resume raises InfraError (Docker/board down) spending the attempt:
        # _safe turns the exception into an infra stop, but the count taken before the raise was never refunded.
        self.fake.runs("OMI-2").mkdir(parents=True, exist_ok=True)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        (self.fake.runs("OMI-2") / "run-1.json").write_text("{}", encoding="utf-8")   # a started round: _safe parks it
        state = runs.load_state(self.sq.root, "OMI-2")
        state["attempts"] = 1
        state["last_stop"] = "findings"
        runs.save_state(self.sq.root, "OMI-2", state)
        with mock.patch.object(runs, "resume", mock.Mock(side_effect=InfraError("docker down"))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)

    def test_stalled_dispatch_parks_and_fix_resumes(self):
        # Catches: a hung run stopping somewhere other than `waiting`, or a stalled fix round not counting.
        detail = "engineer run passed 60 min with no result; see /runs/OMI-2"
        with mock.patch.object(runs, "dispatch", mock.Mock(return_value=runs.Outcome("stalled", detail))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual([(s.key, s.kind, s.detail) for s in stops], [("OMI-2", "stalled", detail)])
        from omi_squad.cli import _stop_line
        self.assertTrue(_stop_line(stops[0]).startswith("OMI-2 stalled: "), _stop_line(stops[0]))
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["last_stop"], "stalled")
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("run the tests in the foreground\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "y\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)   # a stalled fix round counts
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_conflict_goes_back_to_engineer(self):
        # The first run's change to a.go meets another a.go change that lands on develop meanwhile.
        def elsewhere(key, cwd):
            if not (self.fake.tmp / "pushed").exists():
                (self.fake.tmp / "pushed").write_text("1")
                self.fake.push_to_develop({"a.go": "package a // elsewhere\n"})

        def resolve(key, cwd):
            git(cwd, "fetch", "-q", "origin")
            git(cwd, "reset", "-q", "--hard", "origin/develop")
            (cwd / "a.go").write_text("package a // both\n", encoding="utf-8")

        self.fake.agent = self.fake.agent_writes({"a.go": "package a // mine\n"}, also=elsewhere)
        real_resume = runs.resume
        seen = {}

        def resume(sq, board, key, message_file, role="engineer"):
            seen["text"] = (self.fake.runs(key) / Path(message_file).name).read_text(encoding="utf-8")
            self.fake.agent = self.fake.agent_writes({}, also=resolve)
            return real_resume(sq, board, key, message_file, role)

        with mock.patch.object(runs, "resume", resume):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertIn("a.go", seen["text"])
        self.assertIn("feat: elsewhere", seen["text"])
        self.assertEqual(git(self.fake.hub(), "show", "develop:a.go"), "package a // both")
        self.assertEqual(git(self.fake.hub(), "log", "--merges", "--oneline", "develop"), "")


class RefusedDispatch(PipelineBase):
    def test_refused_before_engineer_frees_item(self):
        # Catches: an item left locked and in stage running after dispatch failed before the engineer started (OMI-18).
        real = self.board.agent_run_start
        self.board.agent_run_start = mock.Mock(side_effect=pipeline.SquadError("agent-run start refused"))
        try:
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        finally:
            self.board.agent_run_start = real
        self.assertEqual(self.kinds(stops), [("OMI-2", "refused")])
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertIn("OMI-2", [t["key"] for t in hub.next_tasks(self.sq, self.board)])

    def test_infra_before_any_run_does_not_park(self):
        # Catches: F-25, a waiting hop and a stale stage_before_wait for an item that goes straight back to ready.
        with mock.patch.object(runs, "dispatch", mock.Mock(return_value=runs.Outcome("infra", "slot gone"))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(self.board.show("OMI-2")["stage"], "ready")
        self.assertNotIn("stage_before_wait", runs.load_state(self.sq.root, "OMI-2"))

    def test_infra_after_engineer_ran_keeps_item(self):
        # Catches: started work freed for another run because the session id was not saved yet.
        with mock.patch.object(runs, "collect", mock.Mock(side_effect=InfraError("board gone"))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertTrue((self.fake.runs("OMI-2") / "run-1.json").exists())
        self.assertIsNone(runs.load_state(self.sq.root, "OMI-2")["engineer_session"])
        self.assertEqual(self.board.show("OMI-2")["stage"], "waiting")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["stage_before_wait"], "running")
        self.assertNotEqual(self.board.call("locks"), [])

    def test_board_infra_error_while_parking_keeps_every_stop(self):
        # Catches: a busy board (InfraError) during the park losing the other tasks' stops and the idle step.
        def broken(sq, board, key):
            board.move_stage(key, "gate")
            raise InfraError("slot gone")

        real = self.board.move_stage

        def move_stage(key, stage):
            if stage == "waiting":
                raise InfraError("board busy")
            return real(key, stage)

        with mock.patch.object(pipeline, "gate", broken), mock.patch.object(self.board, "move_stage", move_stage):
            stops = pipeline.run(self.sq, self.board, ["OMI-2", "OMI-3"])
        self.assertEqual([s.key for s in stops], ["OMI-2", "OMI-3"])
        self.assertIn("infra", [s.kind for s in stops])   # the other may be refused: the two race for one lock

    def test_infra_error_in_gate_after_a_run_parks_the_item(self):
        # Catches: an InfraError raised after a run started leaving the item at gate, outside `waiting` (OMI-88).
        self._infra_at_gate()
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("gate", "infra"))
        self.assertTrue(pipeline._waits_for_main(self.sq, self.board.show("OMI-2")))


class Quota(PipelineBase):
    """Every subscription at its usage limit: stop `quota`, the item back to ready, nothing counted."""

    def setUp(self):
        super().setUp()
        add_account(self.sq.root, "B", "tok-B", "--kind", "subscription")
        limited = STREAM_LIMIT
        fake_exec, self.limited = DockerContainers.exec_, set()

        def exec_(_c, slot, argv, *, env=None, **kwargs):
            if argv[0] == "claude" and env and env["CLAUDE_CODE_OAUTH_TOKEN"] in self.limited:
                return mock.Mock(stdout=limited)
            return fake_exec(_c, slot, argv, **kwargs)
        self._exec = mock.patch.object(DockerContainers, "exec_", exec_)
        self._exec.start()

    def tearDown(self):
        self._exec.stop()
        super().tearDown()

    def test_every_subscription_limited_stops_quota(self):
        self.limited = {"tok-A", "tok-B"}
        self.board.call("edit", "OMI-2", "--level", "medium")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self.assertEqual(stops[0].detail,
                         "no engineer profile of level medium can run; engineer: no subscription ready")
        self.assertTrue(pipeline.needs_main(stops[0]))
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)

    def test_cli_line_names_the_reset(self):
        self.limited = {"tok-A", "tok-B"}
        self.board.call("edit", "OMI-2", "--level", "medium")
        code, out, _ = run_cli(self.sq.root, "run", "OMI-2")
        self.assertEqual(code, 10)
        self.assertRegex(out, r"(?m)^OMI-2 quota: no engineer profile of level medium can run; engineer: \S")

    def test_quota_in_a_fix_round_is_not_counted(self):
        # Catches: a usage limit spending one of max_attempts.
        self.fake.verify_plan.write_text("1")   # the gate fails once: the fix round hits the limit
        real = runs.resume

        def resume(*args, **kwargs):
            self.limited = {"tok-A", "tok-B"}
            return real(*args, **kwargs)
        with mock.patch.object(runs, "resume", resume):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "quota")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)
        item = self.board.show("OMI-2")
        self.assertEqual((item["stage"], item["status"]), ("ready", "todo"))
        self.assertEqual(self.board.call("locks"), [])


class Exhausted(PipelineBase):
    squad = {"maxAttempts": 2}

    def test_attempts_exhausted(self):
        finding = self.board.finding("add", "--repo", "sandbox/api", "--file", "a.go", "--line", "1",
                                     "--severity", "nit", "--text", "name")["keys"][0]
        self.fake.verify_plan.write_text("1 1 1 1")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual([(s.kind, s.detail) for s in stops],
                         [("max_attempts", "attempts 2/2: retry with 'omi_squad.py fix OMI-2 <file> --retry'")])
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        self.assertEqual(self.board.finding("show", finding)["status"], "open")
        self.assertEqual(len(self.fake.harness_argvs()), 3)

    def _exhausted(self):
        """OMI-2 parked at max_attempts; returns (attempts, run files, harness runs) before any retry."""
        self.fake.verify_plan.write_text("1 1 1 1")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "max_attempts")])
        self.assertTrue(stops[0].detail.startswith("attempts 2/2"), stops[0].detail)
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual(state["last_stop"], "max_attempts")
        return (state["attempts"], sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")),
                len(self.fake.harness_argvs()))

    def test_fix_at_limit_refused_without_counting(self):
        # Catches: a refused `fix` at the limit counting as an attempt (attempts climbing 2/2 to 5).
        attempts, run_files, harness = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("try again\n", encoding="utf-8")
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix", message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual([(s.kind, s.detail) for s in stops],
                         [("max_attempts", f"attempts {attempts}/2: retry with "
                                           f"'omi_squad.py fix OMI-2 <file> --retry'")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)
        self.assertEqual(len(self.fake.harness_argvs()), harness)   # the engineer was not resumed
        self.assertEqual(self.board.show("OMI-2")["status"], "blocked")

    def test_retry_resets_attempts_and_merges(self):
        # Catches: no way back from max_attempts when develop was red, or a retry losing session, branch or locks.
        attempts, _, harness = self._exhausted()
        self.assertNotEqual(self.board.call("locks"), [])
        self.assertIn("task/OMI-2", git(self.fake.hub(), "branch"))
        self.fake.verify_plan.write_text("0")   # develop fixed: the retry round's gate passes first time
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        self.board.move_status = mock.Mock(wraps=self.board.move_status)
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)
        self.assertIn("in_progress", [c.args[1] for c in self.board.move_status.call_args_list])
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("done", "done"))
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(len(self.fake.harness_argvs()), harness + 1)   # exactly one engineer round
        self.assertIn("--resume", self.fake.harness_argvs()[-1])        # the same session went on

    def _retry_after_last_stop(self, last_stop):
        self._exhausted()
        state = runs.load_state(self.sq.root, "OMI-2")
        state["last_stop"] = last_stop
        runs.save_state(self.sq.root, "OMI-2", state)
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        # the retry reset, then this counted round ran: attempts == 1, not 3
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)
        self.assertIn("retry: attempts reset by main (was 2)",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_retry_resets_at_limit_after_infra_stop(self):
        # Catches: `fix --retry` refusing to reset a task at the limit because its last stop was infra.
        self._retry_after_last_stop("infra")

    def test_retry_resets_at_limit_after_quota_stop(self):
        # Catches: `fix --retry` refusing to reset a task at the limit because its last stop was quota.
        self._retry_after_last_stop("quota")

    def test_retry_ignored_outside_max_attempts(self):
        # Catches: `--retry` after an ordinary findings stop quietly wiping the counter, so the limit never fires.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error",
                                                       "shared.go:L1: risk: unchecked error", "No findings.")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "findings")])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"], start="fix",
                                                 message_file="/runs/OMI-3/fix-1.md")), [("OMI-3", "findings")])
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["attempts"], state["last_stop"]), (1, "findings"))
        (self.fake.runs("OMI-3") / "fix-2.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix",
                             message_file="/runs/OMI-3/fix-2.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual(state["attempts"], 2)   # a plain counted fix round, no reset
        self.assertFalse(state.get("retries"))

    def test_retry_line_survives_gate_fail_then_done(self):
        # Catches: the retry line written before the gate loop, wiped by the next valid report's collect
        # (which rewrites summary.md wholesale), so a retry whose first gate fails leaves no trace.
        self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("1 0")   # the retry round's first gate fails; the engineer's next passes
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        summary = (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8")
        self.assertEqual(summary.count("retry: attempts reset by main (was 2)"), 1)

    def test_retry_infra_error_keeps_trace(self):
        # Catches: a retry round dying with InfraError leaving attempts reset with no trace in summary.md/state.
        attempts, _, _ = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        with mock.patch.object(runs, "resume", mock.Mock(side_effect=InfraError("slot gone"))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                                 message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "infra")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 0)   # reset, and the infra round refunds
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2").get("retries"), [attempts])

    def test_run_dispatches_after_retry_errored_below_limit(self):
        # Catches: `run` refusing a task whose last_stop is max_attempts but whose attempts were reset by a
        # retry that then errored (SquadError -> _free_unstarted leaves last_stop, attempts == 1).
        attempts, _, harness = self._exhausted()
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("develop is fixed now\n", encoding="utf-8")
        with mock.patch.object(runs, "resume", mock.Mock(side_effect=pipeline.SquadError("resume refused"))):
            stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                                 message_file="/runs/OMI-2/fix-1.md", retry=True)
        self.assertEqual(self.kinds(stops), [("OMI-2", "refused")])
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertEqual((state["attempts"], state["last_stop"]), (1, "max_attempts"))
        self.fake.verify_plan.write_text("0")   # the dispatch's gate passes first time
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])   # dispatch goes ahead, not refused
        self.assertEqual(self.kinds(stops), [("OMI-2", "merged")])
        self.assertEqual(len(self.fake.harness_argvs()), harness + 1)

    def test_run_at_limit_refused_without_counting(self):
        # Catches: `run` dispatching a task parked at max_attempts, or counting the refusal.
        attempts, run_files, harness = self._exhausted()
        stops = pipeline.run(self.sq, self.board, ["OMI-2"])
        self.assertEqual(self.kinds(stops), [("OMI-2", "max_attempts")])
        self.assertIn("--retry", stops[0].detail)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)
        self.assertEqual(len(self.fake.harness_argvs()), harness)

    def test_cli_fix_at_limit_without_retry_is_refused(self):
        # Catches: CLI `fix` without --retry spending attempts at the limit instead of refusing (exit 10).
        attempts, run_files, _ = self._exhausted()
        message = self.sq.root / "again.md"
        message.write_text("try again\n", encoding="utf-8")
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(message))
        self.assertEqual(code, 10, err)
        self.assertIn("max_attempts", out)
        self.assertIn("--retry", out)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], attempts)
        self.assertEqual(sorted(p.name for p in self.fake.runs("OMI-2").glob("run-*.json")), run_files)

    def test_cli_fix_retry_is_accepted(self):
        # Catches: `fix --retry` rejected by the parser, or not resetting a task stopped at max_attempts.
        attempts, _, _ = self._exhausted()
        message = self.sq.root / "again.md"
        message.write_text("develop is fixed now\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")   # develop fixed: the retry round's gate passes first time
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // retried\n"})
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(message), "--retry")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.strip().startswith("OMI-2 merged:"), out)
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["attempts"], 1)
        self.assertIn(f"retry: attempts reset by main (was {attempts})",
                      (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))


class HighRisk(PipelineBase):
    def test_high_risk_findings_stop_then_fix(self):
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error", "No findings.")
        stops = pipeline.run(self.sq, self.board, ["OMI-3"])
        self.assertEqual([(s.kind, s.detail) for s in stops], [("findings", "runs/OMI-3/review.md")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        request = (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("git diff origin/develop...HEAD", request)
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        # Catches: a still-open previous finding hidden in the Previous findings section, so it merges unseen.
        self.assertIn("repeat each still-open one as a finding line outside it", requests[0])
        self.assertIn("`## Previous findings` section last in the file", requests[0])
        reviews = self.fake.harness_argvs("reviewer")
        self.assertEqual(len(reviews), 2)
        self.assertIn("--resume", reviews[1])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-3")["attempts"], 1)   # review fixes count


    def test_manual_gate_after_infra_reviews_then_merges(self):
        # Catches: a passing manual gate skipping the review of a high-risk item.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self._infra_at_gate("OMI-3")
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def _reviewer_infra(self, session="r-9"):
        """A reviewer run that ends in an error result and writes no review.md (container or API trouble)."""
        self.fake.reviewer = lambda slot, argv, cwd: result_json(session=session, ok=False)

    def test_review_infra_stop_then_manual_gate_reviews_fresh(self):
        # Catches: an infra stop in review saving reviewed_sha, so the next review resumes a dead session on an
        # empty diff, and `gate` refusing to continue an item left at stage review (OMI-67).
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self._reviewer_infra()
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "infra")])
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["reviewed_sha"], state["reviewer_session"]), (None, None))
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-3")["stage_before_wait"], "review")
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertIn("git diff origin/develop...HEAD", requests[0])
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])

    def test_re_review_infra_stop_starts_the_next_review_fresh(self):
        # Catches: a failed re-review keeping the earlier reviewed_sha/session, so the next one diffs since it.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "findings")])
        self.assertIsNotNone(runs.load_state(self.sq.root, "OMI-3")["reviewed_sha"])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self._reviewer_infra()
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "infra")])
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["reviewed_sha"], state["reviewer_session"]), (None, None))

    def test_re_review_of_a_lost_session_starts_fresh(self):
        # Catches: a re-review whose reviewer session is gone (volume removed) stopping infra once (F-15).
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "findings")])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        write = self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: "" if "--resume" in argv else write(slot, argv, cwd)
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            done = fake_exec(_c, slot, argv, **kwargs)
            if argv[0] == "claude" and "--resume" in argv and "/opt/omi/reviewer" in argv:
                done.stderr = "No conversation found with session ID: r-1"
            return done
        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        reviews = self.fake.harness_argvs("reviewer")
        self.assertIn("--resume", reviews[1])
        self.assertNotIn("--resume", reviews[2])
        self.assertIn("/runs/OMI-3/review-request-full.md", " ".join(reviews[2]))   # it never saw the old diff

    def _findings_stop(self):
        """OMI-3 stopped at review findings: it waits for main."""
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "findings")])

    def test_findings_stop_moves_the_item_to_waiting(self):
        # Catches: an item stopped at findings left at stage review, as if a reviewer still ran on it (OMI-83).
        self._findings_stop()
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("review", "findings"))
        self.assertTrue(pipeline._waits_for_main(self.sq, self.board.show("OMI-3")))
        self.assertEqual(self.fake.stop_alls, [1])   # stopped, its group and sessions kept

    def test_fix_of_a_waiting_item_goes_fixing_then_review(self):
        self._findings_stop()
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.board.move_stage = mock.Mock(wraps=self.board.move_stage)
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        stages = [c.args[1] for c in self.board.move_stage.call_args_list]
        self.assertEqual(stages[0], "fixing")
        self.assertLess(stages.index("fixing"), stages.index("review"))
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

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
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "gate_fail"))
        self.assertEqual(self.board.queue("list"), [])
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        # Its fix is a failed round, like a gate failure inside a pipeline: it counts toward max_attempts.
        attempts = state["attempts"]
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("fix the test\n", encoding="utf-8")
        self.fake.verify_plan.write_text("0")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertEqual(runs.load_state(self.sq.root, "OMI-3")["attempts"], attempts + 1)

    def _conflicting_merge_one(self):
        """merge_one that stops every key at a rebase conflict, as the real one does (stage merging, queue done)."""
        def merge_one(sq, board, key):
            board.move_stage(key, "merging")
            board.queue("done", key)
            pipeline._set_result(sq, key, "conflict", "rebase conflicts")
            return pipeline.Stop(key, "conflict", "rebase conflicts")
        return merge_one

    def test_live_run_parks_a_hand_queued_item_it_drains(self):
        # Catches: a hand-queued waiting item drained by a live run's `_merge` left at stage merging, no stop recorded.
        self._findings_stop()
        self.board.queue("add", "OMI-3")
        with mock.patch.object(pipeline, "merge_one", self._conflicting_merge_one()):
            result = pipeline._merge(self.sq, self.board, "OMI-2")
        self.assertEqual(result["kind"], "conflict")
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")   # its run sends it back to the engineer
        self.assertNotIn("last_stop", runs.load_state(self.sq.root, "OMI-2"))

    def test_hand_queued_item_requeued_after_a_lost_race_still_parks(self):
        # Catches: a hand-queued key requeued after a failed fast-forward, at stage merging on its next pop,
        # losing its hand-queued flag and so left at merging with no stop printed.
        self._findings_stop()
        self.board.queue("add", "OMI-3")
        conflict, calls = self._conflicting_merge_one(), []

        def merge_one(sq, board, key):
            calls.append(key)
            if len(calls) == 1:   # develop moved since the rebase: merge_one requeues, as the real one does
                board.move_stage(key, "merging")
                board.queue("requeue", key)
                return None
            return conflict(sq, board, key)

        with mock.patch.object(pipeline, "merge_one", merge_one):
            stops = pipeline.merge_queued(self.sq, self.board)
        self.assertEqual(calls, ["OMI-3", "OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "conflict")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual((state["stage_before_wait"], state["last_stop"]), ("merging", "conflict"))
        self.assertFalse(state.get("hand_queued"))

    def test_run_merge_ignores_a_stale_hand_queued_flag(self):
        # Catches: a `hand_queued` flag left by a killed `merge` making a run's own key look hand-queued, so its
        # conflict parks it at waiting instead of going back to its engineer.
        self.board.move_stage("OMI-2", "gate")
        state = runs.load_state(self.sq.root, "OMI-2")
        state["hand_queued"] = True
        runs.save_state(self.sq.root, "OMI-2", state)
        with mock.patch.object(pipeline, "merge_one", self._conflicting_merge_one()):
            result = pipeline._merge(self.sq, self.board, "OMI-2")
        self.assertEqual(result["kind"], "conflict")   # the run's fix round reads this and resumes the engineer
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        state = runs.load_state(self.sq.root, "OMI-2")
        self.assertNotIn("last_stop", state)
        self.assertNotIn("hand_queued", state)

    def test_merge_leaves_a_key_not_queued_from_waiting_to_its_pipeline(self):
        # Catches: `merge` parking or printing a key a concurrent `run` queued, which that run sends back to its engineer.
        self.board.move_stage("OMI-2", "gate")
        self.board.queue("add", "OMI-2")
        with mock.patch.object(pipeline, "merge_one", self._conflicting_merge_one()):
            stops = pipeline.merge_queued(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "merging")
        self.assertNotIn("last_stop", runs.load_state(self.sq.root, "OMI-2"))

    def test_gate_on_dead_re_review_goes_on_to_review(self):
        # Catches: a re-review that died (squad process stopped) leaving the item at stage review with
        # last_stop still `findings` from the round before, so `gate` passes without ever running a reviewer.
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: risk: unchecked error")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "findings")])
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        self._reviewer_infra()
        stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "infra")])
        # The squad process died mid re-review: no stage move since, stage stays review, last_stop is the
        # stale findings from the round before, and no reviewer is running any more.
        state = runs.load_state(self.sq.root, "OMI-3")
        state["last_stop"] = "findings"
        runs.save_state(self.sq.root, "OMI-3", state)
        self.board.move_stage("OMI-3", "review")
        self.assertEqual(runs.load_state(self.sq.root, "OMI-3")["last_stop"], "findings")
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        reviews = len(self.fake.harness_argvs("reviewer"))
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, f"OMI-3 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), reviews + 1)   # gate, then a reviewer
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_on_a_findings_item_asks_for_no_empty_review(self):
        # Catches: `gate` on an item stopped at findings re-reviewing reviewed_sha..HEAD with reviewed_sha == HEAD.
        self._findings_stop()
        reviewed = runs.load_state(self.sq.root, "OMI-3")["reviewed_sha"]
        requests, write = [], self.fake.reviewer_writes("No findings.")
        self.fake.reviewer = lambda slot, argv, cwd: requests.append(
            (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")) or write(slot, argv, cwd)
        code, out, err = run_cli(self.sq.root, "gate", "OMI-3")
        self.assertEqual((code, out.strip()), (0, "OMI-3 gate ok"), err)
        self.assertFalse([r for r in requests if f"git diff {reviewed}..HEAD" in r])
        self.assertEqual(self.board.show("OMI-3")["stage"], "waiting")
        self.assertNotIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))

    def test_review_of_an_unchanged_head_reviews_the_whole_diff(self):
        # Catches: a re-review resumed on `git diff <sha>..HEAD` when nothing changed since that review.
        self._findings_stop()
        state = runs.load_state(self.sq.root, "OMI-3")
        self.assertEqual(state["reviewed_sha"], state["gated_sha"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(pipeline.review(self.sq, self.board, "OMI-3"))
        request = (self.fake.runs("OMI-3") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn("git diff origin/develop...HEAD", request)
        self.assertNotIn("--resume", self.fake.harness_argvs("reviewer")[-1])

    def test_fresh_re_review_gets_the_full_diff_on_the_last_reviewer_profile(self):
        # Catches: a re-review that cannot resume running fresh on the since-last-review diff only, on whichever
        # reviewer profile comes first (OMI-77 risk 1).
        self._findings_stop()
        reviewer = runs.last_run(self.sq, "OMI-3", "reviewer")["profile"]
        (self.fake.runs("OMI-3") / "fix-1.md").write_text("check the error\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta, checked\n"})
        requests, write = {}, self.fake.reviewer_writes("No findings.")

        def review(slot, argv, cwd):
            if "--resume" in argv:
                return ""
            path = next(w for w in " ".join(argv).split() if w.startswith("/runs/OMI-3/review-request"))
            requests["fresh"] = (self.fake.runs("OMI-3") / Path(path.rstrip(".,")).name).read_text(encoding="utf-8")
            return write(slot, argv, cwd)
        self.fake.reviewer = review
        fake_exec = DockerContainers.exec_

        def exec_(_c, slot, argv, **kwargs):
            done = fake_exec(_c, slot, argv, **kwargs)
            if argv[0] == "claude" and "--resume" in argv and "/opt/omi/reviewer" in argv:
                done.stderr = "No conversation found with session ID: r-1"
            return done
        self.board.pick = mock.Mock(wraps=self.board.pick)
        with mock.patch.object(DockerContainers, "exec_", exec_):
            stops = pipeline.run(self.sq, self.board, ["OMI-3"], start="fix", message_file="/runs/OMI-3/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertIn("git diff origin/develop...HEAD", requests["fresh"])
        self.assertIn(mock.call(reviewer), self.board.pick.call_args_list)

    def test_status_shows_waiting_with_the_stop(self):
        self._findings_stop()
        code, out, err = run_cli(self.sq.root, "status")
        self.assertEqual(code, 0, err)
        self.assertIn("waiting (findings)", next(x for x in out.splitlines() if x.startswith("OMI-3")))

    def _previous(self, key="OMI-3"):
        """The earlier review whose findings a re-review restates (copied to review-previous.md)."""
        self.fake.runs(key).mkdir(parents=True, exist_ok=True)
        (self.fake.runs(key) / "review.md").write_text("runs.py:L104-117: risk: unchecked\n", encoding="utf-8")

    def test_previous_findings_are_not_new(self):
        # Catches: a re-review that lists its old findings as fixed stopping as `findings` forever (OMI-17).
        previous = "## Previous findings\n\n- `runs.py:L104-117: risk: fixed.`\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "merged")])

    def test_bold_label_inside_previous_findings_keeps_the_section(self):
        # Catches: a bold label with text (`**Fixed:** ...`) ending the section, so old findings count as new.
        previous = ("## Previous findings\n\n**Fixed:** runs.py:L104-117\n"
                    "- `runs.py:L104-117: risk: fixed.`\n")
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "merged")])

    def test_new_finding_before_previous_findings_stops(self):
        previous = "**Previous findings**\n\nruns.py:L104-117: risk: fixed.\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("shared.go:L1: bug: wrong value\n\n" + previous)
        stops = pipeline.run(self.sq, self.board, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])

    def test_new_finding_after_previous_findings_section_stops(self):
        # Catches: a Previous findings section placed first hiding the new findings under a later heading.
        review = ("## Previous findings\n\nruns.py:L104-117: risk: fixed.\n\n"
                  "## New findings\n\nshared.go:L1: bug: wrong value\n")
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(review)
        stops = pipeline.run(self.sq, self.board, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])


    def test_bold_only_label_inside_previous_findings_keeps_the_section(self):
        # Catches: a bold-only label (`**Fixed:**`) ending the section, so old findings count as new.
        previous = "## Previous findings\n\n**Fixed:**\n\nruns.py:L104-117: risk: fixed.\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes("No findings.\n\nVerdict: Ship.\n\n" + previous)
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "merged")])

    def test_new_finding_appended_inside_previous_findings_stops(self):
        # Catches: a new finding written after the previous list, with no heading, hidden as a previous one.
        review = "## Previous findings\n\nruns.py:L104-117: risk: fixed.\nshared.go:L1: bug: wrong value\n"
        self._previous()
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.fake.reviewer = self.fake.reviewer_writes(review)
        stops = pipeline.run(self.sq, self.board, ["OMI-3"])
        self.assertEqual(self.kinds(stops), [("OMI-3", "findings")])


class PlanReview(PipelineBase):
    def test_finish_keeps_review_plan_group(self):
        # Catches: a finishing run stopping the review-plan container of a plan-level item while its review runs.
        # The fixture's feature item is OMI-1 (the packet names OMI-3; the fixture has no OMI-3 feature).
        reviewer = f"omi-1-ws-reviewer-{self.sq.label}"
        self.fake.docker.running.add(reviewer)
        self.fake.docker.labels[reviewer] = {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("OMI-1", self.fake.stop_keeps[-1])
        self.assertNotIn("OMI-2", self.fake.stop_keeps[-1])
        self.assertIn(reviewer, self.fake.docker.running)

    def test_finish_ignores_a_plan_level_item_at_an_active_stage(self):
        # Catches: a change (plan-level, not a task) at an active stage counted as a running task, so _finish
        # never syncs the repos or stops the containers.
        key = self.board.call("add", "change", "Reshape", "--repo", "sandbox/api")["key"]
        self.board.move_stage(key, "gate")
        pipeline._finish(self.sq, self.board, [])
        self.assertEqual(len(self.fake.stop_alls), 1)
        self.assertIn(key, self.fake.stop_keeps[-1])

    def test_finish_keeps_release_group(self):
        # Catches: a finishing run stopping the release container while a release is still running.
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("release", self.fake.stop_keeps[-1])

    def test_review_plan_clears_stale_group(self):
        # Catches: a review-plan starting on the containers an earlier interrupted review-plan left behind.
        pipeline.run(self.sq, self.board, ["OMI-2"])
        order = []
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        with mock.patch.object(release, "full_suite", side_effect=lambda *a, **k: order.append("suite") or (True, "ok")), \
                mock.patch.object(docker_volumes, "remove_group", side_effect=lambda sq, key: order.append(("rm", key))):
            self.assertIsNone(pipeline.review_plan(self.sq, self.board, "docs/plans/p.md"))
        self.assertEqual(order[0], ("rm", "OMI-1"))

    def test_review_plan_diff_since_init(self):
        # Spec 6.7 step 7: one quick review of the whole plan's diff against develop at the start.
        start = runs.load_state(self.sq.root, "OMI-1")["base_sha"]
        self.assertEqual(start, git(self.fake.host, "rev-parse", "develop"))
        pipeline.run(self.sq, self.board, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("a.go:L1: nit: comment style")
        stop = pipeline.review_plan(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind, stop.detail), ("OMI-1", "findings", "runs/OMI-1/review.md"))
        request = (self.fake.runs("OMI-1") / "review-request.md").read_text(encoding="utf-8")
        self.assertIn(f"git diff {start}..origin/develop", request)
        # Catches: the reviewer judging scope blind because the plan lives outside the repo (first real run).
        self.assertIn("/runs/OMI-1/plan.md", request)
        self.assertEqual((self.fake.runs("OMI-1") / "plan.md").read_bytes(),
                         (self.sq.root / "docs/plans/p.md").read_bytes())
        self.assertEqual(self.board.show("OMI-1")["stage"], None)   # the feature item gets no stage
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        self.assertIsNone(pipeline.review_plan(self.sq, self.board, "docs/plans/p.md"))
        code, out, err = run_cli(self.sq.root, "review-plan", "docs/plans/p.md")
        self.assertEqual((code, out.strip()), (0, "no findings"), err)

    def test_review_plan_stops_on_failing_full_suite(self):
        # Catches: the whole plan's review spending tokens on a develop whose full suite is already red.
        pipeline.run(self.sq, self.board, ["OMI-2"])
        with mock.patch.object(release, "full_suite", return_value=(False, "test-squad: FAIL exit 1")):
            stop = pipeline.review_plan(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual((stop.key, stop.kind), ("OMI-1", "suite_fail"))
        self.assertIn("test-squad: FAIL exit 1", stop.detail)
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])
        self.assertEqual(self.board.show("OMI-1")["stage"], None)

    def test_review_plan_suite_runs_in_plan_group_and_is_removed(self):
        # Catches: review-plan's suite using the release group, or leaking its own container when the suite raises.
        pipeline.run(self.sq, self.board, ["OMI-2"])
        with mock.patch.object(release, "full_suite", side_effect=InfraError("docker down")) as suite, \
                mock.patch.object(docker_volumes, "remove_group") as rm:
            with self.assertRaises(InfraError):
                pipeline.review_plan(self.sq, self.board, "docs/plans/p.md")
        self.assertEqual(suite.call_args.kwargs["owner"], "OMI-1")
        self.assertEqual([c.args for c in rm.call_args_list], [(self.sq, "OMI-1")] * 2)   # the stale clear, then the finally
        self.assertNotIn("release", [c.args[1] for c in rm.call_args_list])

    def test_review_plan_runs_reviewer_after_passing_suite(self):
        pipeline.run(self.sq, self.board, ["OMI-2"])
        self.fake.reviewer = self.fake.reviewer_writes("No findings.")
        with mock.patch.object(release, "full_suite", return_value=(True, "test-squad: ok")) as suite:
            self.assertIsNone(pipeline.review_plan(self.sq, self.board, "docs/plans/p.md"))
        suite.assert_called_once()
        self.assertEqual(len(self.fake.harness_argvs("reviewer")), 1)


class Levels(PipelineBase):
    def test_review_plan_asks_level_high(self):
        # Catches: the whole plan's review run on a cheaper reviewer than level high.
        pipeline.run(self.sq, self.board, ["OMI-2"])
        self.board.pick_for = mock.Mock(wraps=self.board.pick_for)
        self.assertIsNone(pipeline.review_plan(self.sq, self.board, "docs/plans/p.md"))
        self.assertEqual({c.args for c in self.board.pick_for.call_args_list}, {("reviewer", "high")})

    def test_review_uses_a_reviewer_of_the_task_risk(self):
        # Catches: a medium-risk task reviewed by the high reviewer (or by a profile named "reviewer").
        self.board.call("edit", "OMI-3", "--risk", "medium")
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-3"])), [("OMI-3", "merged")])
        rows = self.board.call("agent-run", "list", "OMI-3")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer", "reviewer-medium"])
        review = self.fake.harness_argvs("reviewer")[0]
        self.assertEqual(review[review.index("--model") + 1], "sonnet")

    def test_medium_risk_is_reviewed_at_medium(self):
        # Catches: a medium-risk task (Level low) skipping review, or reviewed at the wrong level.
        self.board.call("edit", "OMI-2", "--risk", "medium", "--level", "low")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer-low", "reviewer-medium"])

    def test_low_risk_skips_review(self):
        # Catches: a low-risk task being reviewed.
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertEqual(self.fake.harness_argvs("reviewer"), [])

    def test_high_risk_is_reviewed_at_high_whatever_its_level(self):
        # Catches: the reviewer level following Level instead of risk.
        self.board.call("edit", "OMI-3", "--level", "medium")
        self.fake.agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        pipeline.run(self.sq, self.board, ["OMI-3"])
        rows = self.board.call("agent-run", "list", "OMI-3")["runs"]
        self.assertEqual([r["profile"] for r in rows], ["engineer", "reviewer"])

    def test_pipeline_names_no_profile(self):
        # Catches: a profile name hard-coded in the pipeline (names are free: the level picks the profile).
        text = (Path(pipeline.__file__)).read_text(encoding="utf-8")
        named = [n for n in ('"engineer-deep"', 'profiles["reviewer"]', 'profiles["engineer"]', '"profile": "reviewer"')
                 if n in text]
        self.assertEqual(named, [])

    def test_status_prints_skills_used(self):
        # Catches: the skills a task's runs used missing from `status`.
        self.fake.agent = self.fake.agent_writes({"a.go": "package a // x\n"},
                                                 skills=["omi-skills:execute", "omi-skills:review",
                                                         "omi-skills:review"])
        pipeline.run(self.sq, self.board, ["OMI-2"])
        code, out, err = run_cli(self.sq.root, "status")
        self.assertEqual(code, 0, err)
        line = next(x for x in out.splitlines() if x.startswith("OMI-2"))
        self.assertRegex(line, r"in \d+ out \d+ .*skills execute×1 review×2")


class Parallel(PipelineBase):
    plan = "plan-independent.md"

    def test_two_tasks_merge_serially(self):
        # Review Focus 2: both merge, one at a time, develop only fast-forwards.
        self.fake.agent = self.fake.agent_writes(
            lambda key: {"a.go": "package a // 2\n"} if key == "OMI-2" else {"b.go": "package a // 3\n"},
            session=lambda key: f"s-{key}")
        stops = pipeline.run(self.sq, self.board, ["OMI-2", "OMI-3"])
        self.assertEqual(sorted(self.kinds(stops)), [("OMI-2", "merged"), ("OMI-3", "merged")])
        log = git(self.fake.hub(), *HUB_LOG)
        self.assertIn("feat: OMI-2", log)
        self.assertIn("feat: OMI-3", log)
        self.assertEqual(git(self.fake.hub(), "log", "--merges", "--oneline", "develop"), "")
        self.assertEqual(self.fake.stop_alls, [1])

    def _early_stop_agent(self, first_stopped):
        """OMI-2 stops (blocked) at once; OMI-3 only ends after OMI-2's stop line came out."""
        blocked = self.fake.agent_writes({}, status="BLOCKED", question="no db")
        done = self.fake.agent_writes({"b.go": "x\n"})
        seen = []

        def agent(slot, argv, cwd):
            if "OMI-2" in " ".join(argv):
                return blocked(slot, argv, cwd)
            seen.append(first_stopped.wait(10))
            return done(slot, argv, cwd)
        return agent, seen

    def test_on_stop_fires_when_the_task_stops(self):
        # Catches: stop lines only printed once every pipeline of the wave has ended.
        import threading
        first = threading.Event()
        self.fake.agent, seen = self._early_stop_agent(first)
        got = []
        stops = pipeline.run(self.sq, self.board, ["OMI-2", "OMI-3"],
                             on_stop=lambda s: (got.append(s.key), first.set()))
        self.assertEqual(seen, [True])
        self.assertEqual(got[0], "OMI-2")
        self.assertEqual(sorted(got), ["OMI-2", "OMI-3"])
        self.assertEqual(len(stops), 2)

    def test_cli_prints_each_stop_line_once_as_it_happens(self):
        import threading
        from omi_squad import cli
        first = threading.Event()
        self.fake.agent, seen = self._early_stop_agent(first)
        printed = []
        real = cli._print_stop

        def spy(stop):
            printed.append(stop.key)
            real(stop)
            first.set()
        with mock.patch.object(cli, "_print_stop", spy):
            code, out, err = run_cli(self.sq.root, "run", "OMI-2", "OMI-3")
        self.assertEqual(seen, [True], err)
        self.assertEqual(printed[0], "OMI-2")
        lines = out.strip().splitlines()
        self.assertEqual(sum("OMI-2 blocked: no db" in l for l in lines), 1, out)
        self.assertEqual(sum(l.startswith("OMI-3 ") for l in lines), 1, out)
        self.assertEqual(len(lines), 2, out)
        self.assertEqual(code, 10)

    def test_cli_exit_codes(self):
        code, out, err = run_cli(self.sq.root, "run", "OMI-2")
        self.assertEqual((code, out.strip()), (0, f"OMI-2 merged: {git(self.fake.hub(), 'rev-parse', 'develop')}"), err)
        self.fake.agent = self.fake.agent_writes({"b.go": "x\n"}, status="BLOCKED", question="no db")
        code, out, err = run_cli(self.sq.root, "run", "--wave")
        self.assertEqual((code, out.strip()), (10, "OMI-3 blocked: no db"), err)
        with mock.patch.object(docker_images, "ensure_image", side_effect=InfraError(docker_cli.DAEMON_DOWN)):
            code, out, err = run_cli(self.sq.root, "run", "OMI-3")
        self.assertEqual((code, err.strip()), (3, docker_cli.DAEMON_DOWN))

    def test_cli_fix_copies_message(self):
        self.fake.agent = self.fake.agent_writes({}, status="NEEDS_DECISION", question="q")
        run_cli(self.sq.root, "run", "OMI-2")
        answer = self.sq.root / "answer.md"
        answer.write_text("do it\n", encoding="utf-8")
        self.fake.agent = self.fake.agent_writes({"a.go": "z\n"})
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(answer))
        self.assertEqual(code, 0, err + out)
        self.assertTrue((self.fake.runs("OMI-2") / "report.md").exists())
        self.assertIn("/runs/OMI-2/fix-1.md", " ".join(self.fake.harness_argvs()[-1]))

    def test_cli_merge_brings_slots_up_first(self):
        # Catches: `merge` failing after a run stopped the slots (OMI-17).
        seen = []
        with mock.patch.object(pipeline, "drain_queue", lambda sq, board, **kw: seen.append(len(self.fake.ups)) or []):
            code, out, err = run_cli(self.sq.root, "merge")
        self.assertEqual((code, seen), (0, [1]), err)
        # Catches: `merge` leaving the slots running when no task is active any more.
        self.assertEqual(self.fake.stop_alls, [1])


class TaskGroups(PipelineBase):
    """One Docker group per task: gate in its own container, the group removed on merge, kept on a stop."""

    def test_merge_removes_task_group(self):
        # Catches: a merge leaving the task's containers or work volume behind, removing another task's group,
        # or leaving the session transcript on the shared home volume.
        other = DockerContainers(self.sq).ensure("OMI-3", "gate", home=None, work=False)   # a waiting task's group
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        rms = self.fake.docker.named("rm")
        self.assertEqual(len(rms), 1)
        self.assertTrue(rms[0][3:] and all(n.startswith("omi-2-ws-") for n in rms[0][3:]), rms)
        self.assertIn(other, self.fake.docker.stopped)
        listed = [c for c in self.fake.docker.named("ps") if "label=omi.task=OMI-2" in c]
        self.assertTrue(listed and all(f"label=omi.squad={self.sq.label}" in c for c in listed))
        self.assertIn(["docker", "volume", "rm", docker_volumes._work_volume(self.sq, "OMI-2")], self.fake.docker.calls)
        on_home = [c for c in self.fake.docker.named("run") if "--rm" in c]
        self.assertTrue(any(f"omi-{self.sq.label}-eng-home:/home/node/.claude" in c and "s-1.jsonl" in " ".join(c)
                            for c in on_home), on_home)
        self.assertLess(self.fake.docker.calls.index(on_home[0]), self.fake.docker.calls.index(rms[0]))

    def test_cleanup_keeps_quality_reports(self):
        # Catches: cleanup deleting a finished item's acceptance.md/criteria.md, so `accept`/`require_accepted`
        # lose the report the release gate needs.
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "acceptance.md").write_text("develop: x\n", encoding="utf-8")
        (runs_dir / "criteria.md").write_text("- OMI-1.1: works\n", encoding="utf-8")
        (runs_dir / "scratch.txt").write_text("x\n", encoding="utf-8")
        pipeline._cleanup(self.sq, self.board, "OMI-2")
        self.assertTrue((runs_dir / "acceptance.md").exists())
        self.assertTrue((runs_dir / "criteria.md").exists())
        self.assertFalse((runs_dir / "scratch.txt").exists())

    def test_cleanup_docker_failure_still_merged(self):
        # Catches: a Docker hiccup after develop was fast-forwarded reporting the merged key as infra, or parking it.
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker rm: daemon busy")):
            self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        item = self.board.show("OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(runs.load_state(self.sq.root, "OMI-2")["merge_result"]["kind"], "merged")
        self.assertIn("daemon busy", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_hand_closed_cleanup_failure_does_not_fail_finish(self):
        # Catches: a Docker hiccup cleaning a hand-closed task failing the run/merge that reached idle, instead
        # of leaving a summary.md note for `clean`.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes._work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.board.move_status("OMI-2", "done")
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker rm: daemon busy")):
            self.assertEqual(pipeline._finish(self.sq, self.board, []), [])
        self.assertIn("daemon busy", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertIn("OMI-2", DockerContainers(self.sq).owners())   # nothing was removed: `clean` still finds it

    def test_finish_cleans_a_cancelled_tasks_group(self):
        # Catches: a cancelled task's containers, work volume and run files left behind because _finish
        # only cleans tasks at stage done.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes._work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        state = runs.load_state(self.sq.root, "OMI-2")
        state["engineer_session"] = "s-1"
        runs.save_state(self.sq.root, "OMI-2", state)
        for filename in ("report.md", "summary.md", "run-1.json", "task.md"):
            (runs_dir / filename).write_text("x\n", encoding="utf-8")
        self.board.call("depend", "OMI-3", "OMI-2", "--remove")   # OMI-3 depends on OMI-2 in the fixture
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("cancelled", None))
        pipeline._finish(self.sq, self.board, [])
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertEqual(DockerContainers(self.sq).owners(), set())
        self.assertFalse(any(n.startswith("omi-2-ws-") for n in self.fake.docker.running | self.fake.docker.stopped))
        self.assertNotIn(docker_volumes._work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)

    def test_cleanup_tolerates_a_concurrent_cleanup(self):
        # Catches: two `_cleanup` calls on one key racing (a merge sets `done`, then `_finish` cleans the same
        # key) where the second loses the unlink/rmtree race and errors. Delete the paths after `iterdir` has
        # listed them (F-63): patch `packet.runs_dir` so `iterdir` yields a path that no longer exists.
        import shutil as _shutil
        from omi_squad import packet as _packet
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        (runs_dir / "sub").mkdir(exist_ok=True)
        (runs_dir / "sub" / "x.md").write_text("x\n", encoding="utf-8")
        (runs_dir / "run-1.json").write_text("{}\n", encoding="utf-8")
        real_runs_dir = _packet.runs_dir

        class StaleFolder:
            """Stands in for the runs folder: `exists` is true, `iterdir` lists entries already deleted."""

            def __init__(self, real):
                self._real = real
                self._stale = [real / "sub", real / "run-1.json",
                               real / "phantom-dir", real / "phantom-file"]

            def exists(self):
                return True

            def iterdir(self):
                _shutil.rmtree(self._real / "sub", ignore_errors=True)
                (self._real / "run-1.json").unlink(missing_ok=True)
                return iter(list(self._stale))

            def __truediv__(self, name):
                return self._real / name

            def mkdir(self, *a, **kw):
                return self._real.mkdir(*a, **kw)

        state = {"patched": 0}

        def stale_runs_dir(root, key):
            state["patched"] += 1
            if state["patched"] == 1:
                return real_runs_dir(root, key)   # load_state's state.json read: the real folder
            return StaleFolder(real_runs_dir(root, key))

        with mock.patch.object(_packet, "runs_dir", stale_runs_dir), \
                mock.patch.object(pipeline.packet, "runs_dir", stale_runs_dir):
            pipeline._cleanup(self.sq, self.board, "OMI-2")   # must not raise on the vanished paths
        self.assertFalse((runs_dir / "sub").exists())
        self.assertFalse((runs_dir / "run-1.json").exists())

    def _parked_a_and_b(self):
        """OMI-2 (A) parked at the gate with a started run to resume; OMI-3 (B) parked at `waiting`, gated:
        its branch on the hub and gated_sha set, as a findings stop left it. B is built by hand, like
        `_queued_at_merging`: A and B share shared.go, so B cannot dispatch after A."""
        self._infra_at_gate("OMI-2")
        self.fake.runs("OMI-3").mkdir(parents=True, exist_ok=True)
        agent = self.fake.agent_writes({"shared.go": "package a // beta\n"})
        agent("ignored", ["/runs/OMI-3/task.md", "/opt/omi/engineer"], self.fake.host)
        git(self.fake.host, "push", "-q", "--force-with-lease", f"file://{self.fake.hub()}",
            "HEAD:refs/heads/task/OMI-3")
        state = runs.load_state(self.sq.root, "OMI-3")
        state["base_sha"] = state.get("base_sha") or git(self.fake.hub(), "rev-parse", "develop")
        state["gated_sha"] = git(self.fake.host, "rev-parse", "HEAD")
        state["last_stop"] = "findings"
        runs.save_state(self.sq.root, "OMI-3", state)
        self.board.move_stage("OMI-3", "waiting")
        (self.fake.runs("OMI-2") / "fix-1.md").write_text("still blocked\n", encoding="utf-8")

    def test_run_merges_an_item_queued_while_it_ran(self):
        # Catches: an item main queues while a run is live (`queue add` on a `waiting` item, as the squad
        # skill says) staying at `waiting` after the run ends, until someone runs `merge` by hand. A is live
        # (a fix round, which takes no file locks, so B's locks cannot refuse it); A stops blocked, so its own
        # pipeline never reaches a merge: only `_finish` can merge B.
        self._parked_a_and_b()
        blocked = self.fake.agent_writes({}, status="BLOCKED", question="no db")

        def agent(slot, argv, cwd):
            self.board.queue("add", "OMI-3")   # main queues OMI-3 while OMI-2's run is live
            return blocked(slot, argv, cwd)
        self.fake.agent = agent
        stops = pipeline.run(self.sq, self.board, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "blocked"), ("OMI-3", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.queue("list"), [])

    def test_cli_run_prints_a_stop_drained_by_finish(self):
        # Catches: a stop `_finish` produces (the drained hand-queued merge) never printed by the CLI,
        # because `_run_out` suppressed the whole result once anything was streamed.
        self._parked_a_and_b()
        blocked = self.fake.agent_writes({}, status="BLOCKED", question="no db")

        def agent(slot, argv, cwd):
            self.board.queue("add", "OMI-3")   # main queues OMI-3 while OMI-2's run is live
            return blocked(slot, argv, cwd)
        self.fake.agent = agent
        message = self.sq.root / "again.md"
        message.write_text("still blocked\n", encoding="utf-8")
        code, out, err = run_cli(self.sq.root, "fix", "OMI-2", str(message))
        self.assertEqual(code, 10, err)
        self.assertEqual(sum("OMI-2 blocked: no db" in l for l in out.splitlines()), 1, out)
        self.assertEqual(sum("OMI-3 merged:" in l for l in out.splitlines()), 1, out)
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_gate_clean_that_drains_a_queued_merge_exits_0(self):
        # Catches: `gate` exiting 10 for a merged stop in the finish result, when only a stop that needs
        # main may raise the exit code.
        self._parked_a_and_b()
        self.board.queue("add", "OMI-3")
        self.board.move_status("OMI-2", "blocked")   # a clean gate that does not go on to review/merge
        code, out, err = run_cli(self.sq.root, "gate", "OMI-2")
        self.assertEqual(code, 0, err + out)
        self.assertIn("OMI-2 gate ok", out)
        self.assertIn("OMI-3 merged:", out)
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")

    def test_finish_reports_a_key_queued_while_the_drain_runs(self):
        # Catches: a key main queues while this run's drain is already merging another hand-queued key
        # being merged but left out of the result (a snapshot taken before the drain misses it).
        self._parked_a_and_b()
        self.board.move_stage("OMI-2", "gate")   # not parked yet when the drain starts
        self.board.queue("add", "OMI-3")
        real_merge_one = pipeline.merge_one

        def merge_one(sq, board, key):
            if key == "OMI-3":
                # OMI-2's run stops and parks it, then main queues it, while OMI-3 is merging.
                self.board.move_stage("OMI-2", "waiting")
                self.board.queue("add", "OMI-2")
            return real_merge_one(sq, board, key)
        with mock.patch.object(pipeline, "merge_one", merge_one):
            result = pipeline._finish(self.sq, self.board, [])
        self.assertEqual(self.kinds(result), [("OMI-3", "merged"), ("OMI-2", "merged")])
        self.assertEqual(self.board.queue("list"), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_finish_does_not_report_a_key_queued_by_a_live_run(self):
        # Catches: two runs ending at once each reporting the other's queued merge (a stop printed twice).
        # OMI-3 is queued by a live run (stage merging), not hand-queued from waiting: it belongs to that
        # run's result, so `_finish` of this run must not include it.
        self._parked_a_and_b()
        self.board.move_stage("OMI-3", "merging")   # another live run owns its merge
        self.board.queue("add", "OMI-3")
        result = pipeline._finish(self.sq, self.board, [])
        self.assertNotIn("OMI-3", [s.key for s in result])
        self.assertEqual(self.board.queue("list"), [])   # the drain still merged it for the other run

    def test_merge_reports_a_run_owned_key_left_queued_by_a_killed_run(self):
        # Catches: `merge` (the recovery command) merging a run-owned key a killed run left queued but
        # reporting nothing for it, because no live run will ever read its merge_result.
        self._parked_a_and_b()
        self.board.move_stage("OMI-3", "merging")   # its run queued it, then died before merging
        self.board.queue("add", "OMI-3")
        stops = pipeline.merge_queued(self.sq, self.board)
        self.assertEqual(self.kinds(stops), [("OMI-3", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")
        self.assertEqual(self.board.queue("list"), [])

    def test_blocked_task_keeps_group(self):
        # Catches: a stopped task losing its containers or its uncommitted work when the run ends.
        self.fake.agent = self.fake.agent_writes({}, status="BLOCKED", question="no db")
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "blocked")])
        self.assertEqual(self.fake.docker.named("rm"), [])
        self.assertFalse(any(c[1:3] == ["volume", "rm"] for c in self.fake.docker.calls))
        self.assertEqual(self.fake.stop_alls, [1])
        self.assertEqual(self.fake.docker.running, set())
        self.assertTrue(any(n.startswith("omi-2-ws-engineer") for n in self.fake.docker.stopped))

    def test_hand_closed_task_leaves_no_containers_or_volumes(self):
        # Catches: a task closed by hand (stage done with no merge) leaving its containers, work volume and
        # run files behind in Docker (OMI-148/150 still there 11 hours later).
        # The group is seeded on the fake host directly: `DockerContainers.ensure(work=True)` would mount the shared
        # fake workspace and its a.go would trip the next task's scope check.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes._work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        state = runs.load_state(self.sq.root, "OMI-2")
        state["engineer_session"] = "s-1"
        runs.save_state(self.sq.root, "OMI-2", state)
        for filename in ("report.md", "summary.md", "run-1.json", "task.md"):
            (runs_dir / filename).write_text("x\n", encoding="utf-8")
        self.board.move_status("OMI-2", "done")   # closed by hand: stage done without a merge
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        pipeline._finish(self.sq, self.board, [])
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertEqual(DockerContainers(self.sq).owners(), set())
        self.assertFalse(any(n.startswith("omi-2-ws-") for n in self.fake.docker.running | self.fake.docker.stopped))
        self.assertNotIn(docker_volumes._work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)

    def test_waiting_task_keeps_group_at_finish(self):
        # Catches: the idle cleanup removing the group of a task parked at waiting/blocked, whose sessions
        # and uncommitted work must survive for `fix`.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes._work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.board.move_stage("OMI-2", "waiting")
        self.board.move_status("OMI-2", "blocked")
        pipeline._finish(self.sq, self.board, [])
        self.assertIn("OMI-2", DockerContainers(self.sq).owners())
        self.assertIn(docker_volumes._work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)
        self.assertTrue(any(n.startswith("omi-2-ws-") for n in self.fake.docker.stopped))

    def test_finish_keeps_a_re_review_in_progress(self):
        # Catches: an item in a re-review (stage review, last_stop still findings from the round before) taken
        # for a parked item, so another run's _finish stops every container and kills its reviewer (OMI-288).
        reviewer = docker_naming.container_name(self.sq, "OMI-3", "reviewer")
        self.fake.docker.running.add(reviewer)
        self.fake.docker.labels[reviewer] = {f"omi.squad={self.sq.label}", "omi.task=OMI-3"}
        self.board.move_stage("OMI-3", "review")
        state = runs.load_state(self.sq.root, "OMI-3")
        state["stage_before_wait"], state["last_stop"] = "review", "findings"
        runs.save_state(self.sq.root, "OMI-3", state)
        self.assertFalse(pipeline._waits_for_main(self.sq, self.board.show("OMI-3")))
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertEqual(self.fake.stop_alls, [])       # A counts as active: _finish stops nothing
        self.assertIn(reviewer, self.fake.docker.running)

    def test_review_plan_owner_keeps_group_at_finish(self):
        # Catches: the idle cleanup removing a plan-level owner's group (review-plan runs in the feature
        # item's group), which is not a task at stage done.
        name = docker_naming.container_name(self.sq, "OMI-1", "reviewer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.fake.docker.volumes[docker_volumes._work_volume(self.sq, "OMI-1")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("OMI-1", DockerContainers(self.sq).owners())
        self.assertIn(docker_volumes._work_volume(self.sq, "OMI-1"), self.fake.docker.volumes)

    def test_gate_runs_in_task_gate_container(self):
        # Catches: the gate still exec'ing in a shared slot container, or left running after the step.
        stopped = []
        real = DockerContainers.stop
        with mock.patch.object(DockerContainers, "stop", lambda _c, name: stopped.append(name) or real(_c, name)):
            self.assertEqual(self.kinds(pipeline.run(self.sq, self.board, ["OMI-2"])), [("OMI-2", "merged")])
        gate = [name for name, argv in self.fake.calls if "/opt/omi/jobs/gate_job.py" in argv]
        self.assertTrue(gate)
        self.assertEqual(set(gate), {self.fake.cname("omi-2-ws-gate")})
        self.assertIn(self.fake.cname("omi-2-ws-gate"), stopped)


class GateSelectsByFiles(PipelineBase):
    def _run(self, verify):
        sq = dataclasses.replace(self.sq, apps=[dict(self.sq.apps[0], verify=verify)])
        pipeline.run(sq, self.board, ["OMI-2"])
        calls = [argv for _, argv in self.fake.calls if "gate_job.py" in " ".join(argv) and "verify" in argv]
        return sq, [argv[argv.index("--") + 1] for argv in calls]

    def test_gate_runs_only_commands_covering_task_files(self):
        sq, cmds = self._run([{"run": "echo test-api", "paths": ["a.go"]}, {"run": "echo test-web", "paths": ["web"]},
                              "echo always"])
        self.assertEqual([c.split(" ")[-1] for c in cmds[:2]], ["test-api", "always"])
        self.assertEqual(len(cmds), 3)   # then omi-check
        self.assertIn("skipped: echo test-web", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_gate_with_no_matching_command_still_runs_omi_check(self):
        sq, cmds = self._run([{"run": "echo test-web", "paths": ["web"]}])
        self.assertEqual(len(cmds), 1)
        self.assertIn("omi-check", cmds[0])


class FindingLine(unittest.TestCase):
    def test_formats_reviewers_write(self):
        # Catches: `L9-L22`, emoji or bulleted findings not stopping the run, so they merge unseen (first real run).
        for line in ("a.go:L1: risk: x", "internal/o.go:L9-L22: nit: x", "- `a.go:L3-4: \U0001F535 nit: x`"):
            self.assertTrue(pipeline.FINDING.search("prose\n" + line), line)
        self.assertIsNone(pipeline.FINDING.search("No findings.\nVerdict: Ship."))

if __name__ == "__main__":
    unittest.main()
