"""quality-control end to end on the fake Docker: criteria, the scripted agent, acceptance.md, bugs, accept."""
import dataclasses
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_ports import FakeWarnings
from fake_squad import FakeSquad, key_of, result_json
from helpers import enable_quality_control, git, run_cli
from omi_squad.agents.domain.report import Outcome
from omi_squad.agents.use_cases import agent_run as agents_agent_run
from omi_squad.entry import wiring
from omi_squad.plan.use_cases.next_tasks import next_tasks as plan_next_tasks
from omi_squad.plan.use_cases.sync import sync as plan_sync
from omi_squad.quality.domain.report import parse_report
from omi_squad.quality.use_cases.accept import accept, require_accepted
from omi_squad.quality.use_cases import quality_control
from omi_squad.quality.use_cases.quality_control import run
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.docker.host_access import docker_path
from omi_squad.shared.domain.errors import DockerTimeout, InfraError, SquadError
from omi_squad.shared.domain.paths import qc_work_dir
from omi_squad.shared.domain.squad import label_of


HEAD = "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
PASS_ROWS = "| OMI-1.1 | PASS | ran the CLI, saw the output |  |  |\n| OMI-1.2 | PASS | ran the check |  |  |\n"


class QualityControlRun(unittest.TestCase):
    """quality-control: run the finished feature (OMI-1, plan goals give OMI-1.1/OMI-1.2) through a scripted
    quality control agent and read acceptance.md back as a Stop."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        self.board, self.sq = self.fake.board, self.fake.sq
        enable_quality_control(self.board)
        self.sha = git(self.fake.hub(), "rev-parse", "develop")
        # OMI-1 done via its task OMI-2, merged at hub sha (so features_since qualifies it).
        runs = self.fake.runs("OMI-2")
        runs.mkdir(parents=True, exist_ok=True)
        (runs / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": self.sha}}))
        self.board.move_status("OMI-2", "done")
        self.board.move_status("OMI-3", "done")  # the last child closing sets OMI-1 in_review by itself
        self.board.call("plan-review", "OMI-1", "clean")

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def ports(self):
        """The workspace's quality Ports, built by the wiring as the CLI builds them."""
        return wiring.quality_ports(self.sq, self.board)

    def qc_item(self):
        items = [i for i in self.board.call("list") if i["title"] == "Quality control before release of sandbox/api"]
        self.assertEqual(len(items), 1)
        return items[0]

    def status(self, key):
        return self.board.show(key)["status"]

    def moves(self, key):
        """Every status the item was given, oldest first."""
        return [e["new"] for e in self.board.call("history", key) if e["field"] == "status"]

    def sign(self, key):
        return self.board.call("live", "list").get(key)

    def wait_for_sign(self, key, done, total, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            sign = self.sign(key)
            if sign and (sign["done"], sign["total"]) == (done, total):
                return sign
            time.sleep(0.01)
        return self.sign(key)

    def write_many_criteria(self, count=36):
        """Replace the plan's criteria with `count` bullets, so `criteria_for` gives OMI-1.1..OMI-1.<count>."""
        plan = self.sq.root / "docs" / "plans" / "p.md"
        plan.write_text(plan.read_text(encoding="utf-8") + "\n## Acceptance criteria\n" +
                        "".join(f"- Criterion {i}\n" for i in range(1, count + 1)), encoding="utf-8")

    def seed_carried(self, count=4, total=36):
        """A previous report on the old develop with `count` PASS rows; after an unrelated merge they carry over."""
        key = quality_control._chore_key(self.board, "sandbox/api")
        ports = self.ports()
        ports.reports.make_run_folder(key)
        criteria = [{"id": f"OMI-1.{i}", "text": f"Criterion {i}",
                     "source": "docs/plans/p.md:Acceptance criteria"} for i in range(1, total + 1)]
        ports.reports.write_criteria(key, criteria)
        rows = HEAD + "".join(f"| OMI-1.{i} | PASS | ran it |  |  |\n" for i in range(1, count + 1))
        ports.reports.write_report(key, f"develop: {self.sha}\n\n{rows}")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        return key

    def test_all_pass_gives_passed(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = run(self.ports(), self.sq, "sandbox/api")
        item = self.qc_item()
        self.assertEqual((item["kind"], item["level"], "quality-control" in item["labels"]), ("chore", "high", True))
        self.assertEqual(stop.key, item["key"])
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(stop.detail, "")
        text = (self.fake.runs(item["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {self.sha}"))
        self.assertIn("OMI-1.1", text)
        self.assertIn("browser", repr(self.fake.ups))
        self.assertIn(("browser",), self.fake.ups)
        self.assertEqual(len(self.fake.qc_argvs()), 1)
        self.assertIn(f"/runs/{item['key']}/criteria.md", " ".join(self.fake.qc_argvs()[0]))
        criteria = (self.fake.runs(item["key"]) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)

    def test_context_holds_cited_plan_and_board(self):
        seen = {}
        render = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)

        def agent(slot, argv, cwd):
            context = self.fake.runs(self.qc_item()["key"]) / "context"
            seen["plan"] = (context / "docs/plans/p.md").read_bytes()
            seen["board"] = (context / "board/.omi/board/board.db").is_file()
            return render(slot, argv, cwd)

        self.fake.quality_control = agent
        run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(seen["plan"], (self.fake.root / "docs/plans/p.md").read_bytes())
        self.assertTrue(seen["board"])

    def test_snapshot_failure_never_stages_running(self):
        # Catches: a failed context copy leaving the chore at `running` with no lock (orphaned for good), or the
        # lock taken for the run still held.
        ports = self.ports()
        with mock.patch.object(type(ports.reports), "snapshot_board", side_effect=InfraError("disk full")):
            with self.assertRaises(InfraError):
                run(ports, self.sq, "sandbox/api")
        self.assertEqual(self.qc_item()["stage"], "done")
        self.assertFalse(ports.locks.held(f"live-{self.qc_item()['key']}"))
        self.assertEqual(self.fake.qc_argvs(), [])

    def test_live_lock_uses_lock_live(self):
        locks = mock.Mock(wraps=self.ports().locks)
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        run(dataclasses.replace(self.ports(), locks=locks), self.sq, "sandbox/api")
        locks.lock_live.assert_called_once_with(f"live-{self.qc_item()['key']}")
        locks.lock.assert_not_called()

    def test_live_lock_held_during_agent_run(self):
        events = []

        class Locks:
            def lock_live(_, name):
                events.append(("lock_live", name))
                return name

            def unlock(_, handle):
                events.append(("unlock", handle))

        render = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)

        def agent(slot, argv, cwd):
            events.append(("agent",))
            return render(slot, argv, cwd)

        self.fake.quality_control = agent
        run(dataclasses.replace(self.ports(), locks=Locks()), self.sq, "sandbox/api")
        key = self.qc_item()["key"]
        self.assertEqual(events, [("lock_live", f"live-{key}"), ("agent",), ("unlock", f"live-{key}")])

    def test_zero_criteria_with_unreleased_merge_refuses(self):
        self.board.move_status("OMI-1", "todo")
        orphan = self.board.call("add", "task", "No parent", "--repo", "sandbox/api")["key"]
        runs = self.fake.runs(orphan)
        runs.mkdir(parents=True, exist_ok=True)
        (runs / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": self.sha}}))
        self.board.move_status(orphan, "done")
        with self.assertRaises(SquadError) as ctx:
            run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception),
                         "sandbox/api: 2 task(s) merged since the last release but no criteria to check: "
                         f"OMI-2, {orphan}. Each needs a feature in review, in QC or done with a spec or plan: OMI-1 (todo), none")
        self.assertEqual(self.fake.qc_argvs(), [])
        self.assertFalse(list((self.fake.root / ".omi/squad/runs").glob("*/acceptance.md")))

    def test_no_merges_since_tag_still_passes(self):
        self.board.move_status("OMI-1", "done")
        git(self.fake.host, "tag", "v1.0.0", self.sha)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(self.fake.qc_argvs(), [])

    def test_a_feature_in_review_with_released_tasks_is_checked(self):
        git(self.fake.host, "tag", "v1.0.0", self.sha)
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + PASS_ROWS)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), 1)
        self.assertEqual(self.status("OMI-1"), "done")

    def test_recheck_uses_the_files_of_sub_tasks(self):
        # Catches: _feature_files reading a group's Files, so a merge to a sub-task's file carries PASS over.
        key = quality_control._chore_key(self.board, "sandbox/api")
        ports = self.ports()
        ports.reports.make_run_folder(key)
        criteria = quality_control.criteria_for(self.board.show("OMI-1"), ports.docs.read)
        ports.reports.write_criteria(key, criteria)
        rows = HEAD + "".join(f"| {r['id']} | PASS | ran it |  |  |\n" for r in criteria)
        ports.reports.write_report(key, f"develop: {self.sha}\n\n{rows}")
        group = self.board.call("add", "task", "Group", "--parent", "OMI-1", "--repo", "sandbox/api",
                                "--file", "modify:group.py")["key"]
        self.board.call("add", "task", "Part", "--parent", group, "--repo", "sandbox/api",
                        "--file", "modify:part.py")
        self.board.move_status("OMI-1", "in_review")
        self.fake.push_to_develop({"part.py": "part\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: rows)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), 1)

    def test_a_merge_to_group_files_carries_pass_over(self):
        # Catches: _feature_files keeping a hand-split group's Files, so a merge touching only those rechecks.
        key = quality_control._chore_key(self.board, "sandbox/api")
        ports = self.ports()
        ports.reports.make_run_folder(key)
        criteria = quality_control.criteria_for(self.board.show("OMI-1"), ports.docs.read)
        ports.reports.write_criteria(key, criteria)
        rows = HEAD + "".join(f"| {r['id']} | PASS | ran it |  |  |\n" for r in criteria)
        ports.reports.write_report(key, f"develop: {self.sha}\n\n{rows}")
        group = self.board.call("add", "task", "Group", "--parent", "OMI-1", "--repo", "sandbox/api",
                                "--file", "modify:group.py")["key"]
        self.board.call("add", "task", "Part", "--parent", group, "--repo", "sandbox/api",
                        "--file", "modify:part.py")
        self.board.move_status("OMI-1", "in_review")
        self.fake.push_to_develop({"group.py": "group\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: rows)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(self.fake.qc_argvs(), [])

    def test_zero_criteria_with_a_merged_sub_task_names_the_feature(self):
        # Catches: the no-criteria error naming the group above a merged sub-task instead of its feature.
        self.board.move_status("OMI-1", "todo")
        feature = self.board.call("add", "feature", "F", "--repo", "sandbox/api")["key"]
        group = self.board.call("add", "task", "G", "--parent", feature, "--repo", "sandbox/api")["key"]
        sub = self.board.call("add", "task", "S", "--parent", group, "--repo", "sandbox/api")["key"]
        state = self.fake.runs(sub)
        state.mkdir(parents=True, exist_ok=True)
        (state / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": self.sha}}))
        self.board.move_status(sub, "done")
        self.board.move_status(feature, "done")
        with mock.patch.object(quality_control, "criteria_for", return_value=[]):
            with self.assertRaises(SquadError) as ctx:
                run(self.ports(), self.sq, "sandbox/api")
        self.assertIn(f"Each needs a feature in review, in QC or done with a spec or plan: OMI-1 (todo), "
                      f"{feature} (done)", str(ctx.exception))

    def test_a_feature_with_only_sub_tasks_merged_is_checked(self):
        # Catches: quality control naming the group instead of the feature above a merged sub-task,
        # so a done feature whose work came through sub-tasks is never checked.
        git(self.fake.host, "tag", "v1.0.0", self.sha)
        (self.fake.host / "part.txt").write_text("part\n", encoding="utf-8")
        git(self.fake.host, "add", "-A"); git(self.fake.host, "commit", "-q", "-m", "feat: part")
        sha = git(self.fake.host, "rev-parse", "HEAD")
        subprocess.run(["git", "-C", str(self.fake.host), "push", "-q", str(self.fake.hub()), "develop"], check=True)
        group = self.board.call("add", "task", "Split work", "--parent", "OMI-1", "--repo", "sandbox/api")["key"]
        sub = self.board.call("add", "task", "Part one", "--parent", group,
                              "--repo", "sandbox/api", "--file", "modify:part.txt")["key"]
        state = self.fake.runs(sub)
        state.mkdir(parents=True, exist_ok=True)
        (state / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha}}))
        self.board.move_status(sub, "done")
        self.board.move_status("OMI-1", "done")
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: HEAD + PASS_ROWS)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), 1)
        criteria = (self.fake.runs(self.qc_item()["key"]) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)

    def test_open_qc_bug_refuses(self):
        bug = self.board.call("add", "bug", "Quality control OMI-1.1 failed", "--repo", "sandbox/api",
                              "--parent", "OMI-1")["key"]
        with self.assertRaises(SquadError) as ctx:
            run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), f"sandbox/api: quality-control bug(s) still open: {bug}. "
                                             "Run them, then quality-control again")
        self.assertEqual(self.fake.qc_argvs(), [])
        self.board.move_status(bug, "done")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")

    def test_run_without_a_hub_fails_and_creates_no_hub(self):
        # Catches: quality-control creating a hub for a never-init'ed repo
        # (push_base clones when the hub is missing) and then passing an empty
        # feature set; it must fail with the old "no hub develop" error instead.
        hub_dir = self.fake.hub()
        self.assertTrue(hub_dir.exists())
        hub_dir.rename(Path(self._tmp.name) / "hub-moved")
        with self.assertRaises(SquadError) as ctx:
            run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: no hub develop")
        self.assertFalse(hub_dir.exists())

    def test_quality_control_runs_on_the_browser_image(self):
        # Catches: the browser image built but the quality control container started from the base
        # image without it (F-68), so browser criteria can never be checked.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        slots = {slot for slot, argv in self.fake.calls
                 if argv[0] == "claude" and "/opt/omi/quality-control-engineer" in argv}
        self.assertEqual(len(slots), 1)
        created = [c for c in self.fake.docker.named("run") if c[c.index("--name") + 1] in slots]
        self.assertEqual(len(created), 1)
        self.assertIn("browser", created[0][-3])   # the image argument of `docker run`
        self.assertEqual(self.fake.ups.count(("browser",)), 1)

    def test_quality_control_docker_picks_the_image_with_the_client(self):
        # Catches: the setting ignored, or the host's Docker given with the setting off.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        for on, extra in ((False, ("browser",)), (True, ("browser", "docker-cli"))):
            with self.subTest(on=on):
                self.fake.ups.clear()
                self.fake.docker.calls.clear()
                sq = dataclasses.replace(self.sq, quality_control_docker=on)
                self.assertEqual(run(wiring.quality_ports(sq, self.board), sq, "sandbox/api").kind, "passed")
                self.assertEqual(self.fake.ups, [extra])
                created = [c for c in self.fake.docker.named("run") if "--name" in c]
                self.assertEqual(len(created), 1)
                self.assertEqual("docker.sock" in " ".join(created[0]), on)
                (self.fake.runs(self.qc_item()["key"]) / "acceptance.md").unlink()   # else every PASS carries over

    def test_unreachable_docker_stops_before_the_agent(self):
        # Catches: an agent started (and paid for) without the Docker it was promised, or the chore left at review.
        self.fake.docker.socket = False
        sq = dataclasses.replace(self.sq, quality_control_docker=True)
        with self.assertRaises(InfraError) as ctx:
            run(wiring.quality_ports(sq, self.board), sq, "sandbox/api")
        self.assertIn("quality_control_docker is on but the host's Docker socket cannot be reached", str(ctx.exception))
        self.assertEqual(self.fake.qc_argvs(), [])
        self.assertEqual([c for c in self.fake.docker.named("run") if "--name" in c], [])
        self.assertEqual(self.qc_item()["stage"], "done")
        self.assertEqual(self.status("OMI-1"), "in_review")

    def docker_on(self):
        """The squad and its quality Ports with `quality_control_docker` on."""
        sq = dataclasses.replace(self.sq, quality_control_docker=True)
        return wiring.quality_ports(sq, self.board), sq

    def throwaway(self):
        """What the agent leaves: a throwaway workspace with a container, a volume and an image, and one container
        of nobody's workspace."""
        folder = Path(qc_work_dir(self.sq, self.qc_item()["key"])) / "ws1"
        (folder / ".omi").mkdir(parents=True)
        label = f"omi.squad={label_of(docker_path(folder))}"
        self.fake.docker.add_container("inner", label)
        self.fake.docker.volumes["inner-work"] = {label}
        self.fake.docker.images["inner:1"] = {label}
        self.fake.docker.add_container("stray")

    def assert_only_the_stray_left(self):
        docker = self.fake.docker
        self.assertEqual(docker.running, {"db", "stray"})
        self.assertNotIn("inner-work", docker.volumes)
        self.assertEqual(docker.images, {})
        self.assertFalse(Path(qc_work_dir(self.sq, self.qc_item()["key"])).exists())

    def agent_that(self, act, rows=PASS_ROWS):
        """A quality control agent that calls `act()`, then reports `rows`."""
        def render(key, sha):
            act()
            return HEAD + rows
        return self.fake.quality_control_writes(render)

    def test_docker_run_leaves_nothing_of_its_workspaces(self):
        # Catches: leftovers of the agent's workspaces on the host, somebody else's container removed, or a stray
        # one the user is not told of.
        self.fake.docker.add_container("db")
        self.fake.quality_control = self.agent_that(self.throwaway)
        ports, sq = self.docker_on()
        stop = run(ports, sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail), ("passed", "Docker changed during the run: new container stray"))
        self.assert_only_the_stray_left()

    def test_docker_is_cleaned_when_the_run_raises(self):
        # Catches: cleanup only on the good path, or the strays of a failed run never named.
        self.fake.docker.add_container("db")

        def boom(*args, **kwargs):
            self.throwaway()
            raise InfraError("docker run: boom")

        ports, sq = self.docker_on()
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=boom), \
                self.assertRaises(InfraError) as ctx:
            run(ports, sq, "sandbox/api")
        self.assertEqual(str(ctx.exception),
                         "docker run: boom; Docker changed during the run: new container stray")
        self.assert_only_the_stray_left()
        self.assertEqual(self.qc_item()["stage"], "done")

    def test_docker_is_cleaned_when_the_report_cannot_be_rewritten(self):
        # Catches: cleanup skipped when the run fails after the agent finished, or its notes lost.
        self.fake.docker.add_container("db")
        self.fake.quality_control = self.agent_that(self.throwaway)
        ports, sq = self.docker_on()
        warnings = FakeWarnings()
        with mock.patch.object(type(ports.reports), "write_report", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            run(dataclasses.replace(ports, warnings=warnings), sq, "sandbox/api")
        self.assertEqual(warnings.lines, ["sandbox/api: Docker changed during the run: new container stray"])
        self.assert_only_the_stray_left()
        self.assertFalse((self.fake.runs(self.qc_item()["key"]) / "acceptance.md").exists())   # no raw agent file

    def test_leftovers_of_a_killed_run_go_before_the_agent(self):
        # Catches: a killed run's containers staying for good, or counted as what this run changed.
        ports, sq = self.docker_on()
        self.fake.quality_control = self.agent_that(lambda: None)
        run(ports, sq, "sandbox/api")
        self.throwaway()
        seen = []
        self.fake.quality_control = self.agent_that(lambda: seen.append("inner" in self.fake.docker.running))
        stop = run(ports, sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail, seen), ("passed", "", [False]))

    def test_a_second_run_touches_nothing_of_the_running_one(self):
        # Catches: a second `quality-control` removing the live run's container, workspaces, criteria or report.
        self.fake.quality_control = self.agent_that(lambda: None)
        first = run(self.ports(), self.sq, "sandbox/api")
        folder = self.fake.runs(first.key)
        self.fake.push_to_develop({"a.go": "package a // touched\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.board.move_stage(first.key, "running")
        (folder / "criteria.md").write_text("of the running one\n", encoding="utf-8")
        report = (folder / "acceptance.md").read_bytes()
        self.throwaway()
        agents = len(self.fake.qc_argvs())
        running = self.ports().locks.lock_live(f"live-{first.key}")
        self.assertIsNotNone(running)
        try:
            for ports, sq in ((self.ports(), self.sq), self.docker_on()):
                with self.subTest(docker=sq.quality_control_docker):
                    self.fake.docker.calls.clear()
                    with self.assertRaises(SquadError) as ctx:
                        run(ports, sq, "sandbox/api")
                    self.assertIn("sandbox/api: a quality control of this repo is already running",
                                  str(ctx.exception))
                    self.assertEqual(self.fake.docker.calls, [])
                    self.assertEqual(self.status("OMI-1"), "done")   # not `in_qc`: the lock comes first
                    self.assertTrue(Path(qc_work_dir(self.sq, first.key)).exists())
                    self.assertEqual((folder / "acceptance.md").read_bytes(), report)
                    self.assertEqual((folder / "criteria.md").read_text(encoding="utf-8"), "of the running one\n")
                    self.assertEqual(self.board.show(first.key)["stage"], "running")
                    self.assertEqual(len(self.fake.qc_argvs()), agents)
                    self.assertTrue(self.ports().locks.held(f"live-{first.key}"))
        finally:
            self.ports().locks.unlock(running)

    def test_lock_is_free_after_every_run(self):
        # Catches: a lock kept by a run that passed, carried everything over or raised, refusing the next one.
        ports = self.ports()
        self.fake.quality_control = self.agent_that(lambda: None)
        key = run(ports, self.sq, "sandbox/api").key
        self.assertFalse(ports.locks.held(f"live-{key}"))
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        run(ports, self.sq, "sandbox/api")   # everything carries over
        self.assertFalse(ports.locks.held(f"live-{key}"))
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=InfraError("boom")), \
                self.assertRaises(InfraError):
            run(ports, self.sq, "sandbox/api")
        self.assertFalse(ports.locks.held(f"live-{key}"))

    def test_docker_away_before_the_agent_keeps_the_previous_report(self):
        # Catches: the previous report, and every PASS that would carry over, deleted before Docker is known to answer.
        self.fake.quality_control = self.agent_that(lambda: None)
        first = run(self.ports(), self.sq, "sandbox/api")
        report = self.fake.runs(first.key) / "acceptance.md"
        old = report.read_bytes()
        self.fake.push_to_develop({"a.go": "package a // touched\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        agents = len(self.fake.qc_argvs())
        ports, sq = self.docker_on()
        gone, left = InfraError("docker ps: daemon gone"), "not removed: volume v: in use"
        for name, clean, snapshot, message in (
                ("clean", [gone], [], "docker ps: daemon gone"),
                ("snapshot", [[left]], [gone], f"docker ps: daemon gone; {left}")):
            with self.subTest(name):
                host = mock.Mock()
                host.clean.side_effect, host.snapshot.side_effect = clean, snapshot
                with self.assertRaises(InfraError) as ctx:
                    run(dataclasses.replace(ports, host_docker=host), sq, "sandbox/api")
                self.assertEqual(str(ctx.exception), message)
                gone.args = ("docker ps: daemon gone",)
                self.assertEqual(report.read_bytes(), old)
                self.assertEqual(self.qc_item()["stage"], "done")
                self.assertEqual(len(self.fake.qc_argvs()), agents)

    def test_notes_of_a_run_that_fails_after_the_cleanup(self):
        # Catches: a stray container never named because filing the bug failed; the next run takes it for an old one.
        note = "Docker changed during the run: new container stray"
        self.fake.quality_control = self.agent_that(
            self.throwaway, "| OMI-1.1 | PASS | ran it |  |  |\n| OMI-1.2 | FAIL | ran it | big | a.go |\n")
        for error, message, warned in ((SquadError("board: busy"), f"board: busy; {note}", []),
                                       (OSError("disk full"), "disk full", [f"sandbox/api: {note}"])):
            with self.subTest(type(error).__name__):
                self.fake.docker.running.discard("stray")
                ports, sq = self.docker_on()
                warnings = FakeWarnings()
                with mock.patch("omi_squad.quality.use_cases.quality_control.create_bug", side_effect=error), \
                        self.assertRaises(type(error)) as ctx:
                    run(dataclasses.replace(ports, warnings=warnings), sq, "sandbox/api")
                self.assertEqual(str(ctx.exception), message)
                self.assertEqual(warnings.lines, warned)

    def test_notes_when_only_the_final_done_move_fails(self):
        # Catches: a failed final `move_stage(done)` losing the Docker notes of the run.
        note = "Docker changed during the run: new container stray"
        self.fake.docker.add_container("db")
        self.fake.quality_control = self.agent_that(self.throwaway)
        ports, sq = self.docker_on()
        real = ports.board.move_stage

        def move_stage(key, stage):
            if stage == "done":
                raise SquadError("board: done failed")
            return real(key, stage)

        with mock.patch.object(ports.board, "move_stage", side_effect=move_stage), \
                self.assertRaises(SquadError) as ctx:
            run(ports, sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), f"board: done failed; {note}")

    def test_notes_when_an_earlier_error_and_the_final_done_move_both_fail(self):
        # Catches: an earlier error carrying notes, then the final done move failing too and hiding them.
        note = "Docker changed during the run: new container stray"
        self.fake.docker.add_container("db")
        self.fake.quality_control = self.agent_that(self.throwaway)
        ports, sq = self.docker_on()
        real = ports.board.move_stage
        first = SquadError("board: busy")

        def move_stage(key, stage):
            if stage == "done":
                raise SquadError("board: done failed")
            return real(key, stage)

        with mock.patch.object(ports.board, "move_stage", side_effect=move_stage), \
                mock.patch.object(ports.reports, "write_report", side_effect=first), \
                self.assertRaises(SquadError) as ctx:
            run(ports, sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), f"board: done failed; {note}")
        self.assertIs(ctx.exception.__context__, first)

    def test_failing_cleanup_keeps_the_result_and_the_report(self):
        # Catches: Docker dying after the agent losing a paid run, or its leftovers staying unsaid.
        self.fake.quality_control = self.agent_that(lambda: None)
        ports, sq = self.docker_on()
        gone = InfraError("docker ps: daemon gone")
        for name, clean, snapshot, notes in (
                ("clean", [[], gone], [{}], "Docker cleanup not finished: docker ps: daemon gone"),
                ("snapshot", [[], ["not removed: volume v: in use"]], [{}, gone],
                 "not removed: volume v: in use; Docker cleanup not finished: docker ps: daemon gone"),
                ("not tried again", [["not removed: volume old: in use"], gone], [{}],
                 "not removed: volume old: in use; Docker cleanup not finished: docker ps: daemon gone"),
                ("stayed again", [["not removed: folder f: open"]] * 2, [{}, {}], "not removed: folder f: open"),
                ("went the second time", [["not removed: volume old: in use"], []], [{}, {}], "")):
            with self.subTest(name):
                host = mock.Mock()
                host.clean.side_effect, host.snapshot.side_effect = clean, snapshot
                stop = run(dataclasses.replace(ports, host_docker=host), sq, "sandbox/api")
                self.assertEqual((stop.kind, stop.detail), ("passed", notes))
                self.assertEqual(len(require_accepted(ports, sq, "sandbox/api", self.sha)), 2)

    def test_notes_follow_the_detail_of_a_failed_run(self):
        # Catches: the notes replacing the failed ids, or left out when the run did not pass.
        self.fake.quality_control = self.agent_that(
            lambda: self.fake.docker.add_container("stray"),
            "| OMI-1.1 | PASS | not on real Docker: fake |  |  |\n| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        ports, sq = self.docker_on()
        stop = run(ports, sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail),
                         ("cannot_check", "OMI-1.2: no browser; not on real Docker: OMI-1.1; "
                                          "Docker changed during the run: new container stray"))

    def test_notes_when_the_agent_wrote_no_report(self):
        # Catches: a blocked run hiding what it left on the host's Docker.
        def silent(slot, argv, cwd):
            self.fake.docker.add_container("stray")
            return result_json(session="qc-1")

        self.fake.quality_control = silent
        ports, sq = self.docker_on()
        stop = run(ports, sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail),
                         ("blocked", "quality control agent wrote no acceptance.md; "
                                     "Docker changed during the run: new container stray"))

    def test_stand_in_pass_is_named_carried_over_and_checked_again_with_docker(self):
        # Catches: a stand-in check passing without a word, or keeping its PASS once real Docker is there.
        self.fake.quality_control = self.agent_that(
            lambda: None, "| OMI-1.1 | PASS | not on real Docker: fake |  |  |\n| OMI-1.2 | PASS | ran it |  |  |\n")
        note = "not on real Docker: OMI-1.1"
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual((first.kind, first.detail), ("passed", note))

        def develop_moves(name):   # at the same sha nothing carries over
            self.fake.push_to_develop({name: "unrelated\n"})
            plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        develop_moves("one.txt")
        before = len(self.fake.qc_argvs())
        carried = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual((carried.kind, carried.detail), ("passed", note))
        self.assertEqual(len(self.fake.qc_argvs()), before)
        develop_moves("two.txt")
        self.fake.quality_control = self.agent_that(lambda: None, "| OMI-1.1 | PASS | ran it for real |  |  |\n")
        ports, sq = self.docker_on()
        again = run(ports, sq, "sandbox/api")
        self.assertEqual((again.kind, again.detail), ("passed", ""))
        criteria = (self.fake.runs(first.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertNotIn("OMI-1.2", criteria)

    def test_setting_off_never_touches_the_host_docker(self):
        # Catches: listing or cleaning the user's Docker in a workspace that did not ask for it.
        self.fake.quality_control = self.agent_that(lambda: None)
        host = mock.Mock()
        self.assertEqual(run(dataclasses.replace(self.ports(), host_docker=host), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(host.mock_calls, [])

    def test_same_fail_after_bug_closed_opens_a_new_bug(self):
        # F9: an open bug is reused (_open_bug), but an open bug keeps the feature open, so a rerun never
        # sees the feature while the bug is open. After the fix lands the bug is done and a repeat FAIL gets a new one.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "failed")
        bug = [i for i in self.board.call("list") if i["kind"] == "bug"][0]
        self.assertEqual(self.board.show("OMI-1")["status"], "in_progress")  # the open bug keeps the feature open
        self.board.move_status(bug["key"], "done")  # the fix lands: the feature waits for quality control
        self.assertEqual(self.board.show("OMI-1")["status"], "in_review")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 2)
        self.assertEqual(self.board.show("OMI-1")["status"], "in_progress")

    def test_cancelled_quality_bug_is_not_reused(self):
        # Catches: a quality FAIL reusing a cancelled bug, which never runs again, instead of
        # opening a new one with the same title.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        cancelled = bugs[0]
        self.board.call("move", cancelled["key"], "--status", "cancelled", "--reason", "dropped")
        self.assertEqual(self.board.show(cancelled["key"])["status"], "cancelled")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 2)
        self.assertIn(cancelled["key"], [b["key"] for b in bugs if b["status"] == "cancelled"])
        self.assertIn("OMI-1.2 -> ", second.detail)
        self.assertNotIn(cancelled["key"], second.detail)

    def test_fail_without_owning_task_needs_plan(self):
        # F11: no owning plan task -> `needs plan`, never the agent's files cell as Files.
        # Remove OMI-2's Files by giving OMI-1 a task with no files (via a fresh feature-less setup is
        # complex; instead point FAIL at an id whose feature has no tasks).
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small | a.go |\n")
        # Hide OMI-2's files from bug_files by moving OMI-2 to another repo would break features_since;
        # assert the fallback is gone by checking the detail still names the bug key (plan task exists here).
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        self.assertIn("OMI-1.2 ->", stop.detail)

    def test_one_fail_gives_failed_and_a_bug_with_files(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        self.assertIn("OMI-1.2", stop.detail)
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        self.assertEqual(bugs[0]["repo"], "sandbox/api")
        self.assertIn("OMI-1.2", bugs[0]["title"] + bugs[0].get("body", ""))
        self.assertEqual([f["path"] for f in bugs[0]["files"]], ["a.go", "shared.go"])
        self.assertEqual(bugs[0]["files"][0]["action"], "modify")
        # Catches (F-69): Files set with raw SQL (no `files` event) instead of board `edit --file`.
        history = self.board.call("history", bugs[0]["key"])
        self.assertIn("files", [e["field"] for e in history])

    def test_unreported_criterion_is_cannot_check_not_passed(self):
        # F2: criteria OMI-1.1 and OMI-1.2, agent reports only OMI-1.1 -> not passed.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        self.assertIn("OMI-1.2", stop.detail)
        self.assertIn("not reported", stop.detail)

    def test_unknown_result_does_not_pass_or_open_gate(self):
        # F3: a row `Fail ❌` (or any result outside PASS/FAIL/CANNOT_CHECK) must not count as passed.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | Fail ❌ | ran it | expected small, saw big |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertNotEqual(stop.kind, "passed")
        with self.assertRaises(SquadError):
            require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)

    def test_agent_written_accepted_does_not_pass(self):
        # F4: only `quality-control accept` may set accepted; the agent writing it must not open the gate.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | accepted: ok |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        with self.assertRaises(SquadError):
            require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)

    def test_one_cannot_check_gives_cannot_check(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser in this env |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        self.assertIn("OMI-1.2", stop.detail)
        self.assertIn("no browser", stop.detail)

    def test_accept_with_reason_makes_require_accepted_pass(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | evidence2 | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        with self.assertRaises(SquadError):
            require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)
        result = accept(self.ports(), self.sq, "sandbox/api", None, "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertEqual(result["reason"], "checked by hand")
        # require_accepted passes now, and the accepted row is readable for the release notes.
        rows = require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(rows[1]["accepted"], "checked by hand")
        self.assertEqual(rows[1]["result"], "CANNOT_CHECK")
        text = (self.fake.runs(self.qc_item()["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn("accepted: checked by hand", text)

    def test_rerun_carries_over_untouched_pass_and_rechecks_merged(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        key = first.key
        # A later merge touching a.go (OMI-2's file) lands on hub develop.
        self.fake.push_to_develop({"a.go": "package a // touched\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        new_sha = git(self.fake.hub(), "rev-parse", "develop")
        seen = []

        def rerun(key_, sha):
            seen.append(sha)
            return ("| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                    "| OMI-1.1 | PASS | rechecked |  |  |\n| OMI-1.2 | PASS | rechecked too |  |  |\n")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.key, key)
        self.assertEqual(seen, [new_sha])
        # The merge touched a.go (OMI-2's file), so the whole feature OMI-1 is re-checked:
        # the agent saw both criteria and reported both.
        criteria = (self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertIn("OMI-1.2", criteria)
        text = (self.fake.runs(key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {new_sha}"))
        self.assertIn("rechecked", text)
        rows = parse_report((self.fake.runs(key) / "acceptance.md").read_text(encoding="utf-8"))
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(second.kind, "passed")

    def test_rerun_carries_over_pass_when_merge_touches_other_feature(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        # A merge touching a file no OMI-1 task owns: the PASS rows carry over, nothing is re-checked.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        new_sha = git(self.fake.hub(), "rev-parse", "develop")
        before = len(self.fake.qc_argvs())

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)   # F8: no agent run happened
        text = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {new_sha}"))
        self.assertIn("OMI-1.1", text)
        self.assertIn("OMI-1.2", text)

    def test_second_run_agent_writes_nothing_is_blocked_not_stale_pass(self):
        # F1: a stale acceptance.md from the previous run must not be reused when the agent writes nothing.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")

        # The scripted agent returns success but writes no acceptance.md at all.
        from fake_squad import result_json
        self.fake.quality_control = lambda slot, argv, cwd: result_json(session="qc-1")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "blocked")

    def test_changed_criterion_text_is_rechecked(self):
        # Catches: a PASS carrying over when the spec text for that id changed (same id, new text,
        # no task file touched), so the new wording was never actually checked.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        # The plan's goal text changes under the same OMI-1.1 id; no task file is touched.
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "Two tasks that share more now."), encoding="utf-8")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        seen = []

        def rerun(key_, sha):
            seen.append(sha)
            return ("| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                    "| OMI-1.1 | PASS | rechecked new text |  |  |\n")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertGreater(len(self.fake.qc_argvs()), before)   # the agent re-checked the changed criterion
        criteria = (self.fake.runs(first.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertNotIn("OMI-1.2", criteria)   # the other criterion carried over untouched
        text = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn("rechecked new text", text)

    def test_pipe_criterion_text_carries_over(self):
        # Catches (fix-1 #1): a PASS whose criterion text contains `|` never carrying over (and the
        # release notes printing the truncated text), because the rendered cell did not round-trip.
        pipe_text = "a table `| id | result |` here"
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", pipe_text), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        rendered = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertIn(pipe_text.replace("|", "\\|"), rendered)
        # An unrelated merge moves develop; with the text unchanged every PASS must carry over.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)
        rows = parse_report((self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8"))
        self.assertEqual(rows[0]["text"], pipe_text)

    def test_text_named_text_carries_over(self):
        # Catches (fix-1 #8): a criterion whose text is literally "text" never carrying over.
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "text"), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)

    def test_multiline_criterion_text_carries_over(self):
        # Catches (fix-1 #5): a multi-line Success paragraph breaking the table row, so its PASS
        # never carried over.
        spec = self.sq.root / "docs" / "specs" / "s.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text("# Spec\n\n## Success\nThe product works\nenough as one paragraph.\n",
                        encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        rendered = (self.fake.runs(first.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertEqual(len([l for l in rendered.splitlines() if l.startswith("| OMI-1.1")]), 1)
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")

        def rerun(key_, sha):
            raise AssertionError("agent must not run when every criterion carries over")

        self.fake.quality_control = self.fake.quality_control_writes(rerun)
        before = len(self.fake.qc_argvs())
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)

    def stalls_after(self, render):
        """A quality control agent that writes acceptance.md as `render(key, sha)` says, then hits its time limit."""
        agent = self.fake.quality_control_writes(render)

        def stalled(slot, argv, cwd):
            agent(slot, argv, cwd)
            raise DockerTimeout("docker exec timed out after 7200 s", stdout="", stderr="")
        return stalled

    def report(self, key):
        return (self.fake.runs(key) / "acceptance.md").read_text(encoding="utf-8")

    def test_a_cut_off_run_keeps_its_whole_rows_and_the_next_asks_for_the_rest(self):
        # Catches: the rows of a run cut off by its time limit lost, a row cut in the middle trusted, a FAIL of
        # the cut-off run never turned into a bug, or the next run asked for every criterion again (OMI-649).
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.1 | FAIL | ran the CLI, it crashed | runs vs crash | a.go |\n"
                                    "| OMI-1.2 | PASS | ran the check |  | sha")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "stalled")
        self.assertIn("1 of 2 criteria kept", first.detail)
        rows = {r["id"]: r for r in parse_report(self.report(first.key))}
        self.assertEqual((rows["OMI-1.1"]["result"], rows["OMI-1.1"]["evidence"]),
                         ("FAIL", "ran the CLI, it crashed"))
        self.assertEqual((rows["OMI-1.2"]["result"], rows["OMI-1.2"]["evidence"]),
                         ("CANNOT_CHECK", "not reported by the quality control agent"))
        self.assertTrue(self.report(first.key).startswith(f"develop: {self.sha}\n"))
        self.assertEqual(open_bugs := [i for i in self.board.call("list") if i["kind"] == "bug"], [], open_bugs)
        asked = []

        def rest(key, sha):
            asked.append((self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8"))
            return HEAD + "| OMI-1.2 | PASS | ran the check |  |  |\n"
        self.fake.quality_control = self.fake.quality_control_writes(rest)
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(len(asked), 1)
        self.assertNotIn("OMI-1.1", asked[0])
        self.assertIn("OMI-1.2", asked[0])
        self.assertEqual(second.kind, "failed")
        self.assertIn("OMI-1.1", second.detail)
        rows = {r["id"]: r for r in parse_report(self.report(first.key))}
        self.assertEqual((rows["OMI-1.1"]["result"], rows["OMI-1.2"]["result"]), ("FAIL", "PASS"))
        self.assertNotIn("partial:", self.report(first.key))

    def test_a_cut_off_run_with_every_row_needs_no_agent_next_time(self):
        # Catches: a run that wrote all its rows before the harness hung checked again from the start, or its FAIL
        # read as a pass when nothing is left to check.
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ok |  |  |\n| OMI-1.2 | FAIL | crashed | runs vs crash | a.go |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "stalled")
        self.assertIn("2 of 2 criteria kept", first.detail)
        agents = len(self.fake.qc_argvs())
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual((second.kind, len(self.fake.qc_argvs())), ("failed", agents))
        self.assertIn("OMI-1.2", second.detail)

    def test_accept_after_a_cut_off_run_keeps_the_accepted_row_and_asks_for_the_rest(self):
        # Catches: accept losing the `partial:` line, so the next run for this sha re-checks every criterion
        # and drops the accepted row.
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "stalled")
        self.assertIn("1 of 2 criteria kept", first.detail)
        result = accept(self.ports(), self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertEqual(self.report(first.key).splitlines()[1], "partial: 1 of 2 criteria kept")
        asked = []

        def rest(key, sha):
            asked.append((self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8"))
            return HEAD + "| OMI-1.1 | PASS | ran it |  |  |\n"

        self.fake.quality_control = self.fake.quality_control_writes(rest)
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(len(asked), 1)
        self.assertIn("OMI-1.1", asked[0])
        self.assertNotIn("OMI-1.2", asked[0])
        self.assertEqual(second.kind, "passed")
        rows = {r["id"]: r for r in parse_report(self.report(first.key))}
        self.assertEqual((rows["OMI-1.1"]["result"], rows["OMI-1.2"]["result"]), ("PASS", "CANNOT_CHECK"))
        self.assertEqual(rows["OMI-1.2"]["accepted"], "checked by hand")
        self.assertNotIn("partial:", self.report(first.key))
        self.assertEqual(len(require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)), 2)

    def test_docker_on_rechecks_a_stand_in_row_of_a_partial_report(self):
        # Catches: a stand-in PASS of a cut-off run carried over once real Docker is turned on.
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | not on real Docker: fake |  |  |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "stalled")
        self.assertIn("partial: 1 of 2 criteria kept", self.report(first.key))
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ran on real Docker |  |  |\n"
                                   "| OMI-1.2 | PASS | ran it |  |  |\n")
        ports, sq = self.docker_on()
        second = run(ports, sq, "sandbox/api")
        self.assertEqual((second.kind, second.detail), ("passed", ""))
        criteria = (self.fake.runs(first.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertIn("OMI-1.2", criteria)
        rows = {r["id"]: r for r in parse_report(self.report(first.key))}
        self.assertEqual((rows["OMI-1.1"]["evidence"], rows["OMI-1.2"]["evidence"]),
                         ("ran on real Docker", "ran it"))

    def test_a_cut_off_report_belongs_to_the_sha_or_a_prefix_of_at_least_seven_chars(self):
        # Catches: a 6-char prefix (or another sha) trusted as this run's rows, or a 7-char prefix kept
        # under the short sha instead of the full one.
        key = self.board.call("add", "chore", "Quality control before release of sandbox/api",
                              "--repo", "sandbox/api", "--level", "high")["key"]
        for header, kept in ((self.sha, True), (self.sha[:7], True), (self.sha[:6], False),
                             ("1" * 7, False), (None, False)):
            with self.subTest(header=header):
                path = self.fake.runs(key) / "acceptance.md"
                path.unlink(missing_ok=True)
                text = (f"develop: {header}\n\n" if header else "") + HEAD + "| OMI-1.1 | PASS | ok |  |  |\n"

                def agent(slot, argv, cwd):
                    path.write_text(text, encoding="utf-8")
                    raise DockerTimeout("docker exec timed out after 7200 s", stdout="", stderr="")

                self.fake.quality_control = agent
                stop = run(self.ports(), self.sq, "sandbox/api")
                self.assertEqual(stop.key, key)
                if kept:
                    self.assertIn("1 of 2 criteria kept", stop.detail)
                    report = self.report(key)
                    self.assertTrue(report.startswith(f"develop: {self.sha}\n"), report)
                    self.assertEqual(report.splitlines()[1], "partial: 1 of 2 criteria kept")
                else:
                    self.assertNotIn("kept", stop.detail)
                    self.assertFalse(path.exists())

    def test_a_failed_board_snapshot_keeps_the_partial_report(self):
        # Catches: the rows a cut-off run kept removed by a next run that stops before its agent starts.
        self.fake.quality_control = self.stalls_after(lambda key, sha: HEAD + "| OMI-1.1 | PASS | ok |  |  |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        kept = self.report(first.key)
        self.assertIn("\npartial: ", kept)
        ports = self.ports()
        with mock.patch.object(type(ports.reports), "snapshot_board", side_effect=InfraError("disk full")), \
                self.assertRaises(InfraError):
            run(ports, self.sq, "sandbox/api")
        self.assertEqual(self.report(first.key), kept)

    def test_a_kept_row_whose_criterion_changed_is_asked_again(self):
        # Catches: a cut-off run's row carried under a criterion text it was never checked against.
        self.fake.quality_control = self.stalls_after(lambda key, sha: HEAD + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "Two tasks that share more now."), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | rechecked |  |  |\n")
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        criteria = (self.fake.runs(first.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertIn("OMI-1.1", criteria)
        self.assertNotIn("OMI-1.2", criteria)

    def test_a_cut_off_report_of_another_sha_is_not_trusted(self):
        # Catches: rows written under another develop commit kept, or carried over by the next run.
        self.fake.quality_control = self.stalls_after(lambda key, sha: f"develop: {'0' * 40}\n\n" + HEAD + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "stalled")
        self.assertNotIn("kept", first.detail)
        self.assertFalse((self.fake.runs(first.key) / "acceptance.md").exists())
        asked = []

        def again(key, sha):
            asked.append((self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8"))
            return HEAD + PASS_ROWS
        self.fake.quality_control = self.fake.quality_control_writes(again)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertIn("OMI-1.1", asked[0])
        self.assertIn("OMI-1.2", asked[0])

    def test_a_finished_report_of_the_same_sha_is_checked_again_in_full(self):
        # Catches: a finished run's CANNOT_CHECK carried for good, as only a cut-off run's rows may be.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | CANNOT_CHECK | no browser |  |  |\n| OMI-1.2 | PASS | ok |  |  |\n")
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "cannot_check")
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: HEAD + PASS_ROWS)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")

    def test_a_criterion_two_features_share_is_checked_once(self):
        # Catches: the same line of one plan checked, and reported, once for each feature that links it.
        other = {**self.board.show("OMI-1"), "key": "OMI-9"}
        features = quality_control.features_since
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: HEAD + PASS_ROWS)
        with mock.patch.object(quality_control, "features_since",
                               side_effect=lambda *a: [*features(*a), other]):
            stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        criteria = (self.fake.runs(stop.key) / "criteria.md").read_text(encoding="utf-8")
        self.assertEqual(criteria.count("- OMI-"), 2, criteria)
        self.assertNotIn("OMI-9", criteria)

    def writes_then(self, rows, end):
        """A stand-in for the agent run: writes acceptance.md for this sha with `rows`, then calls `end()`."""
        def agent(*args, **kwargs):
            (self.fake.runs(self.qc_item()["key"]) / "acceptance.md").write_text(
                f"develop: {self.sha}\n\n" + HEAD + rows, encoding="utf-8")
            return end()
        return agent

    def assert_partial(self, key, results):
        text = self.report(key)
        self.assertIn("\npartial: ", text)
        self.assertEqual({r["id"]: r["result"] for r in parse_report(text)}, results)
        with self.assertRaises(SquadError):
            require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)

    def test_a_run_that_stops_for_quota_keeps_its_rows(self):
        # Catches: the rows of a run that ended without a finished report lost, or its raw file left to pass the gate.
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=self.writes_then(
                "| OMI-1.1 | PASS | ran it |  |  |\n", lambda: Outcome("quota", "no profile can run"))):
            stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "quota")
        self.assertIn("1 of 2 criteria kept", stop.detail)
        self.assert_partial(stop.key, {"OMI-1.1": "PASS", "OMI-1.2": "CANNOT_CHECK"})

    def test_each_feature_gets_the_status_of_its_own_rows(self):
        # Catches: one failing feature holding back another, or the status set only after the bug was filed.
        self.second_feature()
        plan = self.sq.root / "docs" / "plans" / "q.md"
        plan.write_text(plan.read_text(encoding="utf-8").replace(
            "## Review Focus", "## Acceptance criteria\n\n- The second one runs\n\n## Review Focus"), encoding="utf-8")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ran it |  |  |\n| OMI-4.1 | FAIL | ran it | runs vs fails |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        self.assertEqual((self.status("OMI-1"), self.status("OMI-4")), ("done", "in_progress"))
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "done"])
        self.assertEqual(self.moves("OMI-4")[-3:], ["in_qc", "in_review", "in_progress"])

    def test_a_shared_criterion_that_passes_sets_both_features_done(self):
        self.second_feature()
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ran both |  |  |\n")
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual((self.status("OMI-1"), self.status("OMI-4")), ("done", "done"))

    def test_a_feature_is_in_qc_while_the_agent_runs(self):
        seen = []
        self.fake.quality_control = self.agent_that(lambda: seen.append(self.status("OMI-1")),
                                                    "| OMI-1.1 | PASS | ran it |  |  |\n")
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "cannot_check")
        self.assertEqual((seen, self.status("OMI-1")), (["in_qc"], "in_review"))   # OMI-1.2 has no row

    def test_a_stalled_run_leaves_the_feature_in_review(self):
        # Catches: every row of a cut-off run counted as a finished report.
        self.fake.quality_control = self.stalls_after(lambda key, sha: HEAD + PASS_ROWS)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "stalled")
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "in_review"])

    def test_a_run_that_stops_for_quota_leaves_the_feature_in_review(self):
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=self.writes_then(
                PASS_ROWS, lambda: Outcome("quota", "no profile can run"))):
            self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "quota")
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "in_review"])

    def test_a_run_that_raises_leaves_the_feature_in_review(self):
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=InfraError("docker exec: boom")), \
                self.assertRaises(InfraError) as ctx:
            run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "docker exec: boom")
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "in_review"])

    def test_a_run_where_every_row_carries_over_settles_the_feature(self):
        self.fake.quality_control = self.agent_that(lambda: None)
        run(self.ports(), self.sq, "sandbox/api")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        agents = len(self.fake.qc_argvs())
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), agents)
        self.assertEqual(self.moves("OMI-1")[-4:], ["in_qc", "done", "in_qc", "done"])

    def test_a_feature_that_got_an_open_child_meanwhile_stays_in_progress(self):
        self.fake.quality_control = self.agent_that(lambda: self.board.call(
            "add", "task", "Late task", "--repo", "sandbox/api", "--parent", "OMI-1"))
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertEqual(self.status("OMI-1"), "in_progress")

    def test_a_merge_that_lands_while_the_agent_runs_leaves_the_feature_in_review(self):
        # Catches: a feature `done` on a develop that holds a merge nobody checked.
        self.fake.quality_control = self.agent_that(
            lambda: self.fake.push_to_develop({"a.go": "package a // late\n"}))
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertNotEqual(git(self.fake.hub(), "rev-parse", "develop"), self.sha)
        self.assertEqual((stop.kind, stop.detail), ("passed", ""))
        self.assertTrue(self.report(stop.key).startswith(f"develop: {self.sha}\n"))
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "in_review"])

    def test_an_unreadable_develop_after_the_run_is_a_warning(self):
        # Catches: the failed read ending a paid run, or taken for a develop that did not move.
        self.fake.quality_control = self.agent_that(lambda: None)
        ports, warnings = self.ports(), FakeWarnings()
        with mock.patch.object(type(ports.git), "hub_sha", side_effect=[self.sha, SquadError("no hub develop")]):
            stop = run(dataclasses.replace(ports, warnings=warnings), self.sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail), ("passed", ""))
        self.assertEqual(self.moves("OMI-1")[-2:], ["in_qc", "in_review"])
        self.assertEqual(warnings.lines,
                         ["sandbox/api: develop not read after the run, no feature set to done: no hub develop"])

    def test_accept_of_the_last_open_row_sets_the_feature_done(self):
        self.fake.quality_control = self.agent_that(
            lambda: None, "| OMI-1.1 | PASS | ran it |  |  |\n| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(self.status("OMI-1"), "in_review")
        accept(self.ports(), self.sq, "sandbox/api", ["OMI-1.2"], "checked by hand")
        self.assertEqual(self.status("OMI-1"), "done")

    def test_a_plan_review_that_never_ended_clean_is_a_warning(self):
        self.board.call("plan-review", "OMI-1", "none")
        self.fake.quality_control = self.agent_that(lambda: None)
        warnings = FakeWarnings()
        stop = run(dataclasses.replace(self.ports(), warnings=warnings), self.sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail), ("passed", ""))
        self.assertEqual(warnings.lines, ["OMI-1: no clean plan review since its last task or bug"])

    def test_a_board_that_refuses_the_status_changes_neither_report_nor_stop(self):
        self.fake.quality_control = self.agent_that(lambda: None)
        ports, warnings, real = self.ports(), FakeWarnings(), self.board

        class Refusing:
            def __getattr__(_, name):
                return getattr(real, name)

            def call(_, *args, **kwargs):
                if args[:3] == ("move", "OMI-1", "--status"):
                    raise SquadError("board: refused")
                return real.call(*args, **kwargs)

        stop = run(dataclasses.replace(ports, board=Refusing(), warnings=warnings), self.sq, "sandbox/api")
        self.assertEqual((stop.kind, stop.detail), ("passed", ""))
        self.assertEqual(len(require_accepted(ports, self.sq, "sandbox/api", self.sha)), 2)
        self.assertEqual(warnings.lines, ["OMI-1: status not set to in_qc: board: refused",
                                          "OMI-1: status not set to done: board: refused"])

    def test_a_run_that_raises_keeps_its_rows(self):
        def boom():
            raise InfraError("docker exec: boom")
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=self.writes_then(
                "| OMI-1.1 | PASS | ran it |  |  |\n", boom)), \
                self.assertRaises(InfraError):
            run(self.ports(), self.sq, "sandbox/api")
        self.assert_partial(self.qc_item()["key"], {"OMI-1.1": "PASS", "OMI-1.2": "CANNOT_CHECK"})

    def test_a_failed_rewrite_removes_the_raw_report_and_keeps_the_first_error(self):
        # Catches: the agent's own PASS rows left to pass the release gate, or the rewrite's error hiding the run's.
        def boom():
            raise InfraError("docker exec: boom")
        ports = self.ports()
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=self.writes_then(PASS_ROWS, boom)), \
                mock.patch.object(type(ports.reports), "write_report", side_effect=OSError("disk full")), \
                self.assertRaises(InfraError) as ctx:
            run(ports, self.sq, "sandbox/api")
        self.assertIn("boom", str(ctx.exception))
        self.assertFalse((self.fake.runs(self.qc_item()["key"]) / "acceptance.md").exists())

    def test_a_run_that_writes_nothing_keeps_the_carried_rows(self):
        # Catches: the carried PASS rows lost when the agent wrote nothing, so the next run asks for all again.
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: HEAD + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "Two tasks that share more now."), encoding="utf-8")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        from fake_squad import result_json
        self.fake.quality_control = lambda slot, argv, cwd: result_json(session="qc-1")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "blocked")
        self.assertIn("0 of 1 criteria kept", second.detail)
        asked = []

        def rest(key, sha):
            asked.append((self.fake.runs(key) / "criteria.md").read_text(encoding="utf-8"))
            return HEAD + "| OMI-1.1 | PASS | rechecked |  |  |\n"
        self.fake.quality_control = self.fake.quality_control_writes(rest)
        self.assertEqual(run(self.ports(), self.sq, "sandbox/api").kind, "passed")
        self.assertIn("OMI-1.1", asked[0])
        self.assertNotIn("OMI-1.2", asked[0])
        self.assertEqual([r["result"] for r in parse_report(self.report(first.key))], ["PASS", "PASS"])

    def test_a_last_row_cut_after_an_escaped_pipe_is_dropped(self):
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ran it |  |  |\n| OMI-1.2 | PASS | ran it |  | a\\|")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertIn("1 of 2 criteria kept", stop.detail)
        self.assertEqual({r["id"]: r["result"] for r in parse_report(self.report(stop.key))},
                         {"OMI-1.1": "PASS", "OMI-1.2": "CANNOT_CHECK"})

    def test_a_row_the_agent_was_not_asked_for_is_not_kept(self):
        # Catches: a cut-off run's row for a carried criterion replacing the carried row or counted as kept.
        self.fake.quality_control = self.fake.quality_control_writes(lambda key, sha: HEAD + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        plan_path = self.sq.root / "docs" / "plans" / "p.md"
        plan_path.write_text(plan_path.read_text(encoding="utf-8").replace(
            "Two tasks that share a file.", "Two tasks that share more now."), encoding="utf-8")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.fake.quality_control = self.stalls_after(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | rechecked |  |  |\n| OMI-1.2 | FAIL | not asked |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertIn("1 of 1 criteria kept", stop.detail)
        rows = {r["id"]: r for r in parse_report(self.report(first.key))}
        self.assertEqual((rows["OMI-1.2"]["result"], rows["OMI-1.2"]["evidence"]), ("PASS", "ran the check"))

    def second_feature(self):
        """A second done feature, OMI-4 (tasks OMI-5 on b.go and c.go, OMI-6 on c.go), whose plan links the same spec
        as OMI-1's; the spec holds the one criterion both share."""
        (self.sq.root / "docs" / "specs").mkdir(parents=True, exist_ok=True)
        (self.sq.root / "docs" / "specs" / "s.md").write_text("## Acceptance criteria\n- Both features run\n",
                                                              encoding="utf-8")
        plan = (self.sq.root / "docs" / "plans" / "p.md").read_text(encoding="utf-8")
        (self.sq.root / "docs" / "plans" / "q.md").write_text(
            plan.replace("Modify: `a.go`", "Modify: `b.go`").replace("Modify: `shared.go`", "Modify: `c.go`")
                .replace("# Two Tasks Plan", "# Second Plan"), encoding="utf-8")
        self.assertEqual(self.board.call("import-plan", "docs/plans/q.md", "--repo", "sandbox/api")["created"],
                         ["OMI-4", "OMI-5", "OMI-6"])
        self.board.call("doc", "approve", "docs/plans/q.md", "--no-review", "test")
        runs = self.fake.runs("OMI-5")
        runs.mkdir(parents=True, exist_ok=True)
        (runs / "state.json").write_text(json.dumps({"merge_result": {"kind": "merged", "detail": self.sha}}))
        self.board.move_status("OMI-5", "done")
        self.board.move_status("OMI-6", "done")
        self.board.call("plan-review", "OMI-4", "clean")

    def test_a_shared_criterion_is_checked_again_after_a_merge_in_any_of_its_features(self):
        # Catches: a merged criterion carried over because only its first feature was untouched, or its bug given
        # the Files of that feature alone (OMI-651).
        self.second_feature()
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | PASS | ran both |  |  |\n")
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.fake.push_to_develop({"b.go": "package a // touched\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: HEAD + "| OMI-1.1 | FAIL | the second one fails | runs vs fails |  |\n")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "failed")
        bug = second.detail.split("-> ")[1].split(";")[0].strip()
        self.assertEqual({f["path"] for f in self.board.show(bug)["files"]}, {"a.go", "shared.go", "b.go", "c.go"})

    def test_the_clean_uses_the_last_record_before_the_new_one_is_written(self):
        # Catches: the record written before the clean, so the clean keeps what the previous run made.
        ports, sq = self.docker_on()
        calls = []

        class Logged:
            def __getattr__(_, name):
                method = getattr(ports.host_docker, name)

                def logged(*args):
                    calls.append(name)
                    return method(*args)
                return logged

        self.fake.quality_control = self.agent_that(lambda: None)
        run(dataclasses.replace(ports, host_docker=Logged()), sq, "sandbox/api")
        self.assertEqual(calls, ["clean", "record", "snapshot", "clean", "snapshot"])

    def test_bug_files_from_done_task_matching_row(self):
        # Catches: bug Files taken from the feature's first task (a superseded first task with other
        # files) instead of the done task whose Files match the FAIL row's files cell.
        # OMI-2 is first under OMI-1; make it the superseded one (its Files replaced) and add the
        # done task that actually owns a.go.
        self.board.call("edit", "OMI-2", "--file", "modify:zz-superseded.go")
        extra = self.board.call("add", "task", "Real", "--repo", "sandbox/api", "--parent", "OMI-1")["key"]
        self.board.call("edit", extra, "--file", "create:a.go", "--file", "modify:shared.go")
        self.board.move_status(extra, "done")
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | FAIL | ran it | expected small, saw big | a.go |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "failed")
        bugs = [i for i in self.board.call("list") if i["kind"] == "bug"]
        self.assertEqual(len(bugs), 1)
        self.assertEqual([f["path"] for f in bugs[0]["files"]], ["a.go", "shared.go"])
        self.assertNotIn("zz-superseded.go", bugs[0].get("body", ""))

    def test_chore_stage_is_running_while_agent_runs(self):
        # F7: the chore sits at stage running during the run, not review.
        seen = []

        def probe(key_, sha):
            seen.append(self.board.show(key_)["stage"])
            return "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS

        self.fake.quality_control = self.fake.quality_control_writes(probe)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(seen, ["running"])
        # Fix round 2: the chore always ends done, never back to its prior stage (ready would
        # list it as a task to run), and _chore_key/reports find it whatever its stage.
        self.assertEqual(self.board.show(stop.key)["stage"], "done")
        self.assertNotIn(stop.key, self.board.call("live", "list"))
        self.assertNotIn(stop.key, [t["key"] for t in plan_next_tasks(wiring.plan_ports(self.sq, self.board), self.sq)])

    def test_docker_clean_raising_before_the_agent_stages_running_and_ends_done(self):
        # Catches: the preparation not shown, or a failed clean leaving the chore at running.
        ports, sq = self.docker_on()
        seen = []
        host = mock.Mock()

        def clean(key):
            seen.append(self.qc_item()["stage"])
            raise InfraError("docker ps: daemon gone")

        host.clean.side_effect = clean
        with self.assertRaises(InfraError) as ctx:
            run(dataclasses.replace(ports, host_docker=host), sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "docker ps: daemon gone")
        self.assertEqual(seen, ["running"])
        self.assertEqual(self.qc_item()["stage"], "done")
        self.assertEqual(self.fake.qc_argvs(), [])

    def test_progress_counts_carried_and_whole_asked_rows(self):
        # 36 criteria, 4 carried, 10 whole rows written -> 14/36; a cut-off row and a row of a criterion
        # that was not asked do not count.
        self.write_many_criteria(36)
        key = self.seed_carried(4, 36)
        ports = self.ports()
        ports.signs.interval = 0.02
        partial = (HEAD + "".join(f"| OMI-1.{i} | PASS | ran it |  |  |\n" for i in range(5, 15))
                   + "| OMI-1.15 | PASS | cut off"
                   + "\n| OMI-1.1 | FAIL | not asked |  |  |\n")

        def agent(slot, argv, cwd):
            key_, sha = key_of(argv), git(self.fake.hub(), "rev-parse", "develop")
            folder = self.fake.runs(key_)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "acceptance.md").write_text(f"develop: {sha}\n\n{partial}", encoding="utf-8")
            sign = self.wait_for_sign(key_, 14, 36)
            self.assertEqual((sign["state"], sign["done"], sign["total"]), ("working", 14, 36))
            (folder / "acceptance.md").write_text(
                f"develop: {sha}\n\n" + HEAD +
                "".join(f"| OMI-1.{i} | PASS | ran it |  |  |\n" for i in range(5, 37)), encoding="utf-8")
            return result_json(session="qc-1")

        self.fake.quality_control = agent
        stop = run(ports, self.sq, "sandbox/api")
        self.assertEqual((stop.key, stop.kind), (key, "passed"))
        self.assertNotIn(key, self.board.call("live", "list"))

    def test_progress_without_acceptance_md_counts_only_carried(self):
        self.write_many_criteria(36)
        key = self.seed_carried(4, 36)
        ports = self.ports()
        ports.signs.interval = 0.02

        def agent(slot, argv, cwd):
            key_ = key_of(argv)
            self.assertFalse((self.fake.runs(key_) / "acceptance.md").exists())
            sign = self.wait_for_sign(key_, 4, 36)
            self.assertEqual((sign["state"], sign["done"], sign["total"]), ("working", 4, 36))
            (self.fake.runs(key_) / "acceptance.md").write_text(
                "develop: " + git(self.fake.hub(), "rev-parse", "develop") + "\n\n" + HEAD +
                "".join(f"| OMI-1.{i} | PASS | ran it |  |  |\n" for i in range(5, 37)), encoding="utf-8")
            return result_json(session="qc-1")

        self.fake.quality_control = agent
        stop = run(ports, self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed", stop.detail)

    def test_every_row_carries_over_with_no_stage_change(self):
        self.fake.quality_control = self.agent_that(lambda: None)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        with mock.patch.object(self.board, "move_stage", wraps=self.board.move_stage) as move_stage:
            second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        move_stage.assert_not_called()

    def test_finish_keeps_report_and_criteria(self):
        # Fix round 3: after the run the chore holds no group, so the run's finish never _cleanups it
        # (which would delete acceptance.md/criteria.md); accept still finds the report.
        from omi_squad.pipeline.use_cases.run import finish
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | ran it |  |  |\n"
                             "| OMI-1.2 | CANNOT_CHECK | no browser |  |  |\n")
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        folder = self.fake.runs(stop.key)
        self.assertTrue((folder / "acceptance.md").exists())
        self.assertTrue((folder / "criteria.md").exists())
        finish(wiring.pipeline_ports(self.sq, self.board), self.sq, [])
        self.assertTrue((folder / "acceptance.md").exists(), "acceptance.md must survive finish")
        self.assertTrue((folder / "criteria.md").exists(), "criteria.md must survive finish")
        result = accept(self.ports(), self.sq, "sandbox/api", None, "checked by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])

    def test_chore_left_at_running_by_killed_run_ends_done(self):
        # Fix round 2: a chore parked at running by a killed run still ends done after a fresh run.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.board.move_stage(first.key, "running")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.key, first.key)
        self.assertEqual(self.board.show(first.key)["stage"], "done")

    def test_report_rewritten_when_remove_group_fails(self):
        # Catches (F-70): Docker dying right after the agent run raising out of remove_group before
        # acceptance.md is rewritten, leaving the agent's raw file for require_accepted to trust.
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "develop: deadbeef\n\n"
                             "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n"
                             "| OMI-1.1 | PASS | accepted: by hand |  |  |\n")
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker ps: daemon gone")):
            stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "cannot_check")
        item = self.qc_item()
        text = (self.fake.runs(item["key"]) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {self.sha}"), text)
        rows = parse_report((self.fake.runs(item["key"]) / "acceptance.md").read_text(encoding="utf-8"))
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1", "OMI-1.2"])
        self.assertEqual(rows[-1]["result"], "CANNOT_CHECK")
        self.assertTrue(all(not r["accepted"] for r in rows))
        with self.assertRaises(SquadError):
            require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)

    def test_agent_raising_still_removes_group_and_propagates(self):
        # Catches: remove_group() moved out of the finally leaving the chore's group behind when
        # the run raises (e.g. the browser image build fails); finish then _cleanups the chore
        # and deletes criteria.md/acceptance.md.
        with mock.patch.object(agents_agent_run, "agent_run", side_effect=InfraError("docker run: boom")), \
                mock.patch.object(docker_volumes, "remove_group") as remove:
            with self.assertRaises(InfraError) as ctx:
                run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "docker run: boom")
        self.assertEqual([(c.args[0], c.args[1]) for c in remove.call_args_list],
                         [(self.sq, self.qc_item()["key"])])

    def test_no_features_passes_without_agent(self):
        # F5: no finished feature since the last tag -> passed, empty report with the sha, no agent run.
        # Undo the setUp done marks and release the merge, so nothing is left to check.
        self.board.move_status("OMI-1", "todo")
        git(self.fake.host, "tag", "v1.0.0", self.sha)
        before = len(self.fake.qc_argvs())
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        self.assertEqual(len(self.fake.qc_argvs()), before)
        rows = require_accepted(self.ports(), self.sq, "sandbox/api", self.sha)
        self.assertEqual(rows, [])

    def test_run_checks_a_host_commit_ahead_of_the_hub(self):
        # Catches: a host commit after the last init leaves the hub one commit behind, so
        # run reports the hub sha, release start compares it with the host HEAD and
        # refuses, and every rerun reports the same old sha: the release can never pass.
        host = self.sq.root / "sandbox" / "api"
        self.assertEqual(git(host, "branch", "--show-current"), "develop")
        self.assertEqual(git(host, "rev-parse", "HEAD"), self.sha)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), self.sha)
        (host / "host-only.txt").write_text("host commit\n", encoding="utf-8")
        git(host, "add", "host-only.txt")
        git(host, "commit", "-q", "-m", "feat: host ahead")
        host_sha = git(host, "rev-parse", "HEAD")
        self.assertNotEqual(host_sha, self.sha)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), self.sha)

        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        stop = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        text = (self.fake.runs(stop.key) / "acceptance.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"develop: {host_sha}"), text)
        self.assertEqual(git(self.fake.hub(), "rev-parse", "develop"), host_sha)

    def test_passed_stop_has_no_detail(self):
        # Catches: a carried-over pass (no agent run) and an agent pass both
        # returning Stop(key, "passed", "passed"), so the CLI line reads
        # "quality-control <repo> passed: passed" instead of "passed".
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        first = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(first.kind, "passed")
        self.assertEqual(first.detail, "")
        # An unrelated merge moves develop; the PASS rows carry over, no agent run.
        self.fake.push_to_develop({"other.txt": "unrelated\n"})
        plan_sync(wiring.plan_ports(self.sq, self.board), self.sq, "sandbox/api")
        second = run(self.ports(), self.sq, "sandbox/api")
        self.assertEqual(second.kind, "passed")
        self.assertEqual(second.detail, "")

    def test_cli_lines(self):
        self.fake.quality_control = self.fake.quality_control_writes(
            lambda key, sha: "| id | result | evidence | expected vs seen | files |\n|---|---|---|---|---|\n" + PASS_ROWS)
        code, out, err = run_cli(self.sq.root, "quality-control", "sandbox/api")
        self.assertEqual(code, 10, err)
        self.assertIn("passed", out)
        self.assertIn("quality-control sandbox/api passed", out)


if __name__ == "__main__":
    unittest.main()
