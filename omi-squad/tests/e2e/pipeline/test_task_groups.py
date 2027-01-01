"""One Docker group per task: gate in its own container, the group removed on merge, kept on a stop."""
from unittest import mock

from fake_squad import PipelineBase
from helpers import HUB_LOG, git, run_cli
from omi_squad.entry import wiring
from omi_squad.plan.use_cases.init import init
from omi_squad.plan.use_cases.next_tasks import next_tasks
from omi_squad.pipeline.domain.stops import waits_for_main
from omi_squad.pipeline.use_cases import merge
from omi_squad.pipeline.use_cases.run import finish, run
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.docker.containers import DockerContainers
from omi_squad.shared.domain import naming as docker_naming
from omi_squad.shared.domain.errors import InfraError

SUB_PLAN = """# Sub-tasks Plan

### Task 5: Group

**Depends:** none · **Risk:** low

**Files:**
- Modify: `a.go`

- [ ] **Step 1: Write the failing test.**

### Task 5.1: First

**Depends:** none · **Risk:** low

**Files:**
- Modify: `a.go`

- [ ] **Step 1: Write the failing test.**

### Task 5.2: Second

**Depends:** none · **Risk:** low

**Files:**
- Modify: `shared.go`

- [ ] **Step 1: Write the failing test.**

### Task 6: After

**Depends:** Task 5 · **Risk:** low

**Files:**
- Modify: `c.go`

- [ ] **Step 1: Write the failing test.**
"""


class TaskGroups(PipelineBase):
    """One Docker group per task: gate in its own container, the group removed on merge, kept on a stop."""

    def test_merge_removes_task_group(self):
        # Catches: a merge leaving the task's containers or work volume behind, removing another task's group,
        # or leaving the session transcript on the shared home volume.
        other = DockerContainers(self.sq).ensure("OMI-3", "gate", home=None, work=False)   # a waiting task's group
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        rms = self.fake.docker.named("rm")
        self.assertEqual(len(rms), 1)
        self.assertTrue(rms[0][3:] and all(n.startswith("omi-2-ws-") for n in rms[0][3:]), rms)
        self.assertIn(other, self.fake.docker.stopped)
        listed = [c for c in self.fake.docker.named("ps") if "label=omi.task=OMI-2" in c]
        self.assertTrue(listed and all(f"label=omi.squad={self.sq.label}" in c for c in listed))
        self.assertIn(["docker", "volume", "rm", docker_volumes.work_volume(self.sq, "OMI-2")], self.fake.docker.calls)
        on_home = [c for c in self.fake.docker.named("run") if "--rm" in c]
        self.assertTrue(any(f"omi-{self.sq.label}-eng-home:/home/node/.claude" in c and "s-1.jsonl" in " ".join(c)
                            for c in on_home), on_home)
        self.assertLess(self.fake.docker.calls.index(on_home[0]), self.fake.docker.calls.index(rms[0]))

    def test_cleanup_docker_failure_still_merged(self):
        # Catches: a Docker hiccup after develop was fast-forwarded reporting the merged key as infra, or parking it.
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker rm: daemon busy")):
            self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        item = self.board.show("OMI-2")
        self.assertEqual((item["status"], item["stage"]), ("done", "done"))
        self.assertEqual(RunState(self.sq).load("OMI-2")["merge_result"]["kind"], "merged")
        self.assertIn("daemon busy", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))

    def test_hand_closed_cleanup_failure_does_not_fail_finish(self):
        # Catches: a Docker hiccup cleaning a hand-closed task failing the run/merge that reached idle, instead
        # of leaving a summary.md note for `clean`.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes.work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.board.move_status("OMI-2", "done")
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker rm: daemon busy")):
            self.assertEqual(finish(self.ports(), self.sq, []), [])
        self.assertIn("daemon busy", (self.fake.runs("OMI-2") / "summary.md").read_text(encoding="utf-8"))
        self.assertIn("OMI-2", DockerContainers(self.sq).owners())   # nothing was removed: `clean` still finds it

    def test_finish_cleans_a_cancelled_tasks_group(self):
        # Catches: a cancelled task's containers, work volume and run files left behind because finish
        # only cleans tasks at stage done.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes.work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        state = RunState(self.sq).load("OMI-2")
        state["engineer_session"] = "s-1"
        RunState(self.sq).save("OMI-2", state)
        for filename in ("report.md", "summary.md", "run-1.json", "task.md"):
            (runs_dir / filename).write_text("x\n", encoding="utf-8")
        self.board.call("depend", "OMI-3", "OMI-2", "--remove")   # OMI-3 depends on OMI-2 in the fixture
        self.board.call("move", "OMI-2", "--status", "cancelled", "--reason", "dropped")
        self.assertEqual((self.board.show("OMI-2")["status"], self.board.show("OMI-2")["stage"]), ("cancelled", None))
        finish(self.ports(), self.sq, [])
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertEqual(DockerContainers(self.sq).owners(), set())
        self.assertFalse(any(n.startswith("omi-2-ws-") for n in self.fake.docker.running | self.fake.docker.stopped))
        self.assertNotIn(docker_volumes.work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)

    def test_run_merges_an_item_queued_while_it_ran(self):
        # Catches: an item main queues while a run is live (`queue add` on a `waiting` item, as the squad
        # skill says) staying at `waiting` after the run ends, until someone runs `merge` by hand. A is live
        # (a fix round, which takes no file locks, so B's locks cannot refuse it); A stops blocked, so its own
        # pipeline never reaches a merge: only `finish` can merge B.
        self._parked_a_and_b()
        blocked = self.fake.agent_writes({}, status="BLOCKED", question="no db")

        def agent(slot, argv, cwd):
            self.board.queue("add", "OMI-3")   # main queues OMI-3 while OMI-2's run is live
            return blocked(slot, argv, cwd)
        self.fake.agent = agent
        stops = run(self.ports(), self.sq, ["OMI-2"], start="fix",
                             message_file="/runs/OMI-2/fix-1.md")
        self.assertEqual(self.kinds(stops), [("OMI-2", "blocked"), ("OMI-3", "merged")])
        self.assertEqual(self.board.show("OMI-3")["stage"], "done")
        self.assertIn("feat: OMI-3", git(self.fake.hub(), *HUB_LOG))
        self.assertEqual(self.board.queue("list"), [])

    def test_cli_run_prints_a_stop_drained_by_finish(self):
        # Catches: a stop `finish` produces (the drained hand-queued merge) never printed by the CLI,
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
        real_merge_one = merge.merge_one

        def merge_one(p, sq, key):
            if key == "OMI-3":
                # OMI-2's run stops and parks it, then main queues it, while OMI-3 is merging.
                self.board.move_stage("OMI-2", "waiting")
                self.board.queue("add", "OMI-2")
            return real_merge_one(p, sq, key)
        with mock.patch.object(merge, "merge_one", merge_one):
            result = finish(self.ports(), self.sq, [])
        self.assertEqual(self.kinds(result), [("OMI-3", "merged"), ("OMI-2", "merged")])
        self.assertEqual(self.board.queue("list"), [])
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")

    def test_finish_does_not_report_a_key_queued_by_a_live_run(self):
        # Catches: two runs ending at once each reporting the other's queued merge (a stop printed twice).
        # OMI-3 is queued by a live run (stage merging), not hand-queued from waiting: it belongs to that
        # run's result, so `finish` of this run must not include it.
        self._parked_a_and_b()
        self.board.move_stage("OMI-3", "merging")   # another live run owns its merge
        self.board.queue("add", "OMI-3")
        result = finish(self.ports(), self.sq, [])
        self.assertNotIn("OMI-3", [s.key for s in result])
        self.assertEqual(self.board.queue("list"), [])   # the drain still merged it for the other run

    def test_blocked_task_keeps_group(self):
        # Catches: a stopped task losing its containers or its uncommitted work when the run ends.
        self.fake.agent = self.fake.agent_writes({}, status="BLOCKED", question="no db")
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "blocked")])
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
        self.fake.docker.volumes[docker_volumes.work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        runs_dir = self.fake.runs("OMI-2")
        runs_dir.mkdir(parents=True, exist_ok=True)
        state = RunState(self.sq).load("OMI-2")
        state["engineer_session"] = "s-1"
        RunState(self.sq).save("OMI-2", state)
        for filename in ("report.md", "summary.md", "run-1.json", "task.md"):
            (runs_dir / filename).write_text("x\n", encoding="utf-8")
        self.board.move_status("OMI-2", "done")   # closed by hand: stage done without a merge
        self.assertEqual(self.board.show("OMI-2")["stage"], "done")
        finish(self.ports(), self.sq, [])
        self.assertEqual(sorted(p.name for p in runs_dir.iterdir()), ["report.md", "state.json", "summary.md"])
        self.assertEqual(DockerContainers(self.sq).owners(), set())
        self.assertFalse(any(n.startswith("omi-2-ws-") for n in self.fake.docker.running | self.fake.docker.stopped))
        self.assertNotIn(docker_volumes.work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)

    def test_waiting_task_keeps_group_at_finish(self):
        # Catches: the idle cleanup removing the group of a task parked at waiting/blocked, whose sessions
        # and uncommitted work must survive for `fix`.
        name = docker_naming.container_name(self.sq, "OMI-2", "engineer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.fake.docker.volumes[docker_volumes.work_volume(self.sq, "OMI-2")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-2"}
        self.board.move_stage("OMI-2", "waiting")
        self.board.move_status("OMI-2", "blocked")
        finish(self.ports(), self.sq, [])
        self.assertIn("OMI-2", DockerContainers(self.sq).owners())
        self.assertIn(docker_volumes.work_volume(self.sq, "OMI-2"), self.fake.docker.volumes)
        self.assertTrue(any(n.startswith("omi-2-ws-") for n in self.fake.docker.stopped))

    def test_finish_keeps_a_re_review_in_progress(self):
        # Catches: an item in a re-review (stage review, last_stop still findings from the round before) taken
        # for a parked item, so another run's finish stops every container and kills its reviewer (OMI-288).
        reviewer = docker_naming.container_name(self.sq, "OMI-3", "reviewer")
        self.fake.docker.running.add(reviewer)
        self.fake.docker.labels[reviewer] = {f"omi.squad={self.sq.label}", "omi.task=OMI-3"}
        self.board.move_stage("OMI-3", "review")
        state = RunState(self.sq).load("OMI-3")
        state["stage_before_wait"], state["last_stop"] = "review", "findings"
        RunState(self.sq).save("OMI-3", state)
        self.assertFalse(waits_for_main(self.board.show("OMI-3")))
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertEqual(self.fake.stop_alls, [])       # A counts as active: finish stops nothing
        self.assertIn(reviewer, self.fake.docker.running)

    def test_review_plan_owner_keeps_group_at_finish(self):
        # Catches: the idle cleanup removing a plan-level owner's group (review-plan runs in the feature
        # item's group), which is not a task at stage done.
        name = docker_naming.container_name(self.sq, "OMI-1", "reviewer-x")
        self.fake.docker.running.add(name)
        self.fake.docker.labels[name] = {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.fake.docker.volumes[docker_volumes.work_volume(self.sq, "OMI-1")] = \
            {f"omi.squad={self.sq.label}", "omi.task=OMI-1"}
        self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        self.assertIn("OMI-1", DockerContainers(self.sq).owners())
        self.assertIn(docker_volumes.work_volume(self.sq, "OMI-1"), self.fake.docker.volumes)

    def test_gate_runs_in_task_gate_container(self):
        # Catches: the gate still exec'ing in a shared slot container, or left running after the step.
        stopped = []
        real = DockerContainers.stop
        with mock.patch.object(DockerContainers, "stop", lambda _c, name: stopped.append(name) or real(_c, name)):
            self.assertEqual(self.kinds(run(self.ports(), self.sq, ["OMI-2"])), [("OMI-2", "merged")])
        jobs = [(name, argv[2]) for name, argv in self.fake.calls if "/opt/omi/jobs/gate_job.py" in argv]
        self.assertEqual(jobs[0][1], "lint")   # the end of the engineer's run, in its own container
        gate = [name for name, _ in jobs[1:]]
        self.assertTrue(gate)
        self.assertEqual(set(gate), {self.fake.cname("omi-2-ws-gate")})
        self.assertIn(self.fake.cname("omi-2-ws-gate"), stopped)

    def _import_sub_plan(self):
        (self.fake.host / "c.go").write_text("package a\n", encoding="utf-8")
        git(self.fake.host, "add", "-A")
        git(self.fake.host, "commit", "-q", "-m", "feat: c")
        (self.sq.root / "docs" / "plans" / "q.md").write_text(SUB_PLAN, encoding="utf-8")
        created = self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"]
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        return created

    def test_next_follows_the_sub_tasks(self):
        # Catches: `next` offering a group as a task, or a task that depends on it starting before all its parts.
        _, group, first, second, after = self._import_sub_plan()
        init(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/q.md")
        listed = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/q.md")]
        self.assertEqual(set(listed), {first, second})
        self.assertNotIn(group, listed)
        self.board.move_status(first, "done")
        listed = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/q.md")]
        self.assertEqual(listed, [second])
        self.assertNotIn(after, listed)
        self.board.move_status(second, "done")
        self.assertEqual(self.board.show(group)["status"], "done")
        listed = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq, "docs/plans/q.md")]
        self.assertIn(after, listed)

    def test_sub_tasks_of_a_half_done_task_wait(self):
        # Catches: a sub-task starting while its group is half done at stage waiting.
        plan = SUB_PLAN.split("### Task 5.1:")[0]
        (self.sq.root / "docs" / "plans" / "q.md").write_text(plan, encoding="utf-8")
        _, group = self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"]
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        self.board.move_stage(group, "waiting")
        sub = self.board.call("add", "task", "First", "--parent", group, "--repo", "sandbox/api",
                              "--file", "modify:a.go")["key"]
        self.board.move_stage(sub, "ready")
        self.assertTrue(self.board.show(sub)["waits_for"])
        listed = [t["key"] for t in next_tasks(wiring.plan_ports(self.sq, self.board), self.sq)]
        self.assertNotIn(group, listed)
        self.assertNotIn(sub, listed)


if __name__ == "__main__":
    unittest.main()
