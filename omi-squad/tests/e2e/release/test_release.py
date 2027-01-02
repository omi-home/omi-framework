"""release / release finish on real git (bare origin, hub, host repo); gh and the full suite patched."""
import dataclasses
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_ports import FakeContainers, FakeJobs, FakeWarnings
from helpers import PLUGIN, git, make_repo, make_root, run_cli, write_acceptance
from omi_squad.entry import wiring
from omi_squad.quality.use_cases.accept import accept, require_accepted
from omi_squad.quality.use_cases.quality_control import run as quality_run
from omi_squad.release.use_cases import start as start_use
from omi_squad.release.use_cases.finish import finish
from omi_squad.release.use_cases.start import start
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import InfraError, SquadError

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go", "verify": ["go test ./..."]}]}}


class Release(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.root = make_root(tmp / "ws", SETTING)
        self.host = make_repo(self.root / "sandbox" / "api", {"a.go": "package a\n"})
        git(self.host, "branch", "main")
        self.origin = tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        git(self.host, "remote", "add", "origin", str(self.origin))
        git(self.host, "push", "-q", "origin", "main", "develop")
        (self.host / "b.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: b")
        self.sq = settings_file.load(self.root)
        hub_dir = hub_path(self.sq, "sandbox/api")
        hub_dir.parent.mkdir(parents=True)
        subprocess.run(["git", "clone", "-q", "--bare", str(self.host), str(hub_dir)], check=True)
        self.board = BoardClient(self.root, SCRIPT)
        self.done = self.board.call("add", "task", "B", "--repo", "sandbox/api")["key"]
        self.board.move_stage(self.done, "done")
        self.gh = mock.patch.object(Git, "gh", side_effect=self.fake_gh)
        self.suite = mock.patch.object(start_use, "full_suite", return_value=(True, "go test ./...: ok"))
        self.gh_calls = []
        self.removed = []
        self.remove = mock.patch.object(docker_volumes, "remove_group",
                                        side_effect=lambda sq, owner: self.removed.append(owner))
        self.gh.start(); self.suite.start(); self.remove.start()

    def tearDown(self):
        self.gh.stop(); self.suite.stop(); self.remove.stop()
        self._tmp.cleanup()

    def fake_gh(self, repo, *args):
        self.gh_calls.append(args)
        if args[:2] == ("pr", "create"):
            return "https://github.com/o/r/pull/7"
        if args[:2] == ("pr", "view"):
            return json.dumps({"state": self.pr_state})
        raise AssertionError(args)

    def qc_item(self):
        key = self.board.call("add", "chore", "Quality control before release of sandbox/api",
                              "--repo", "sandbox/api", "--level", "high")["key"]
        self.board.call("label", key, "quality-control")
        return key

    def accepted(self, rows=None, sha=None):
        """Create the chore and an accepted report for `sha` (default hub develop)."""
        key = self.qc_item()
        sha = sha or git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop")
        write_acceptance(self.root, key, sha, rows or [("OMI-1.1", "PASS", "ran it", "", "")])
        return key, sha

    def user_merges(self):
        """The user merges the release PR on GitHub: a merge commit of develop into main on origin."""
        scratch = Path(self._tmp.name) / "scratch"
        subprocess.run(["git", "clone", "-q", "-b", "main", str(self.origin), str(scratch)], check=True)
        git(scratch, "config", "user.name", "u"); git(scratch, "config", "user.email", "u@localhost")
        git(scratch, "merge", "-q", "--no-ff", "-m", "Merge pull request #7", "origin/develop")
        git(scratch, "push", "-q", "origin", "main")

    def test_start_refuses_without_report(self):
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("quality-control sandbox/api", str(ctx.exception))

    def test_quality_control_pushes_first_then_release_start_passes(self):
        # Catches: a host commit after the last init leaving the hub behind, so
        # quality-control reports the hub sha, release start compares it with
        # the host HEAD and refuses, and every rerun reports the old sha.
        # Empty-feature path (no done feature, so no agent run): quality.run must
        # still push_base first, so its report sha is the host HEAD and
        # release.start's gate (host HEAD) accepts it. Without the push the
        # report carries the hub sha and the gate refuses forever.
        (self.host / "c.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: c")
        host_sha = git(self.host, "rev-parse", "HEAD")
        hub_sha = git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop")
        self.assertNotEqual(host_sha, hub_sha)
        stop = quality_run(wiring.quality_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(stop.kind, "passed")
        folder = self.root / ".omi" / "squad" / "runs" / stop.key
        self.assertTrue((folder / "acceptance.md").read_text(encoding="utf-8").startswith(f"develop: {host_sha}"))
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"), host_sha)
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})

    def test_start_refuses_with_older_sha(self):
        _, sha = self.accepted()
        (self.host / "c.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: c")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("quality-control sandbox/api", str(ctx.exception))

    def test_start_refuses_with_unaccepted_cannot_check(self):
        key, sha = self.accepted([("OMI-1.1", "PASS", "ran it", "", ""),
                                  ("OMI-1.2", "CANNOT_CHECK", "no browser", "", "")])
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("quality-control sandbox/api", str(ctx.exception))

    def test_start_proceeds_when_accepted_and_notes_not_verified(self):
        key, sha = self.accepted([("OMI-1.1", "PASS", "ran it", "", ""),
                                  ("OMI-1.2", "CANNOT_CHECK", "accepted: skipped by hand", "", "")])
        # The criterion text for the notes comes from criteria.md next to the report.
        folder = self.root / ".omi" / "squad" / "runs" / key
        (folder / "criteria.md").write_text("- OMI-1.2: Settings list works (from docs/specs/s.md:Acceptance criteria)\n",
                                             encoding="utf-8")
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})
        changelog = (self.host / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("### Not verified", changelog)
        self.assertIn("- OMI-1.2: Settings list works (skipped by hand)", changelog)

    def test_start_accepts_newest_matching_report_when_an_older_one_exists(self):
        # Catches: the gate picking an older report (mtime tie / stale chore) over the current sha's report.
        _, sha = self.accepted(sha="0" * 40)
        _, sha = self.accepted()
        # Force the stale report's mtime newer (coarse filesystems tie; either way sha must win).
        import os
        stale = next(p for p in (self.root / ".omi" / "squad" / "runs").glob("*/acceptance.md"))
        fresh_key = self.board.call("list", "--repo", "sandbox/api")[-1]["key"]
        fresh = self.root / ".omi" / "squad" / "runs" / fresh_key / "acceptance.md"
        if stale != fresh:
            t = fresh.stat().st_mtime + 100
            os.utime(stale, (t, t))
        rows = require_accepted(wiring.quality_ports(self.sq, self.board), self.sq, "sandbox/api", sha)
        self.assertEqual([r["id"] for r in rows], ["OMI-1.1"])

    def test_start_proceeds_when_a_partial_report_was_accepted(self):
        # Catches: accept dropping the `partial:` line of a cut-off report, so the release gate sees an
        # accepted report that the next quality-control run cannot carry over.
        key, sha = self.accepted([("OMI-1.1", "PASS", "ran it", "", ""),
                                  ("OMI-1.2", "CANNOT_CHECK", "no browser", "", "")])
        path = self.root / ".omi" / "squad" / "runs" / key / "acceptance.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines.insert(1, "partial: 1 of 2 criteria kept")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result = accept(wiring.quality_ports(self.sq, self.board), self.sq, "sandbox/api", None, "by hand")
        self.assertEqual(result["accepted"], ["OMI-1.2"])
        self.assertEqual(path.read_text(encoding="utf-8").splitlines()[1], "partial: 1 of 2 criteria kept")
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})

    def test_start_proceeds_with_empty_report_for_sha(self):
        # F5: a release with no finished features: quality-control wrote an empty report for this sha.
        self.accepted(rows=[])
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})

    def test_start_and_finish(self):
        self.accepted()
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})
        self.assertEqual(git(self.origin, "log", "-1", "--format=%s", "develop"), "chore(release): v0.1.0")
        self.assertTrue((self.host / "CHANGELOG.md").read_text(encoding="utf-8").startswith("## v0.1.0 ("))
        create = [c for c in self.gh_calls if c[:2] == ("pr", "create")][0]
        body = create[create.index("--body") + 1]
        self.assertIn("go test ./...: ok", body)
        self.assertIn("- b", body)
        milestones = {m["name"]: m for m in self.board.call("milestone", "list")}
        self.assertEqual(milestones["v0.1.0"]["state"], "open")
        self.assertEqual(self.board.show(self.done)["milestone"], "v0.1.0")
        self.assertEqual(git(hub_path(self.sq, "sandbox/api"), "rev-parse", "develop"),
                         git(self.host, "rev-parse", "develop"))

        self.pr_state = "OPEN"
        with self.assertRaises(SquadError) as ctx:
            finish(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: release PR #7 is not merged yet")

        self.user_merges()
        self.pr_state = "MERGED"
        self.assertEqual(finish(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api"), {"version": "v0.1.0", "tag": "v0.1.0"})
        self.assertEqual(git(self.origin, "rev-parse", "v0.1.0^{commit}"), git(self.origin, "rev-parse", "main"))
        self.assertEqual(git(self.origin, "rev-parse", "develop"), git(self.origin, "rev-parse", "main"))
        self.assertEqual({m["name"]: m["state"] for m in self.board.call("milestone", "list")}["v0.1.0"], "closed")
        self.assertFalse((self.root / ".omi" / "squad" / "release-sandbox--api.json").exists())
        self.assertEqual(self.removed, ["release"] * 2)   # start (before and after); finish touches no container

    def test_finish_works_without_docker(self):
        self.accepted()
        start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.user_merges()
        self.pr_state = "MERGED"
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker ps: no daemon")):
            self.assertEqual(finish(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api"),
                             {"version": "v0.1.0", "tag": "v0.1.0"})
        self.assertEqual({m["name"]: m["state"] for m in self.board.call("milestone", "list")}["v0.1.0"], "closed")

    def test_failed_cleanup_keeps_the_result_of_start(self):
        self.accepted()
        warnings = FakeWarnings()
        ports = dataclasses.replace(wiring.release_ports(self.sq, self.board), warnings=warnings)
        with mock.patch.object(docker_volumes, "remove_group", side_effect=[None, InfraError("docker ps: no daemon")]):
            data = start(ports, self.sq, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})
        self.assertEqual(warnings.lines, ["the release containers were not removed: docker ps: no daemon"])

    def test_failed_cleanup_keeps_the_error_of_start(self):
        self.accepted()
        with mock.patch.object(docker_volumes, "remove_group", side_effect=[None, InfraError("docker ps: no daemon")]):
            with mock.patch.object(start_use, "full_suite", return_value=(False, "FAIL")):
                with self.assertRaises(SquadError) as ctx:
                    start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn("full suite failed", str(ctx.exception))

    def test_stale_group_that_cannot_be_removed_stops_start(self):
        self.accepted()
        with mock.patch.object(docker_volumes, "remove_group", side_effect=InfraError("docker ps: no daemon")):
            with self.assertRaises(InfraError):
                start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(self.gh_calls, [])

    def test_start_refused_while_an_item_waits_for_main(self):
        # Catches: a release cut while an item stopped at findings still waits for main (it left stage review).
        waiting = self.board.call("add", "task", "W", "--repo", "sandbox/api")["key"]
        self.board.move_stage(waiting, "waiting")
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertIn(waiting, str(ctx.exception))
        self.assertIn("wait", str(ctx.exception))

    def test_a_draft_review_runs_and_no_task_does(self):
        self.accepted()
        review = self.board.call("add", "chore", "Plan reviews of sandbox/api",
                                 "--repo", "sandbox/api", "--level", "medium")["key"]
        self.board.call("label", review, "plan-review")
        self.board.move_stage(review, "review")
        waiting_review = self.board.call("add", "chore", "Another plan review",
                                         "--repo", "sandbox/api", "--level", "medium")["key"]
        self.board.call("label", waiting_review, "plan-review")
        self.board.move_stage(waiting_review, "waiting")
        self.assertEqual(start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api"),
                         {"version": "v0.1.0", "pr": 7})

    def test_a_draft_review_and_a_task_at_gate_name_only_the_task(self):
        self.accepted()
        review = self.board.call("add", "chore", "Plan reviews of sandbox/api",
                                 "--repo", "sandbox/api", "--level", "medium")["key"]
        self.board.call("label", review, "plan-review")
        self.board.move_stage(review, "review")
        task = self.board.call("add", "task", "G", "--repo", "sandbox/api")["key"]
        self.board.move_stage(task, "gate")
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(f"tasks still in flight: {task}; release when they stop", str(ctx.exception))

    def test_slots_stopped_when_suite_fails(self):
        self.accepted()
        self.suite.stop()
        with mock.patch.object(start_use, "full_suite", return_value=(False, "FAIL")):
            with self.assertRaises(SquadError):
                start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.suite.start()
        self.assertEqual(self.removed, ["release"] * 2)   # start (before and after)

    def test_slots_stopped_on_error(self):
        self.accepted()
        with mock.patch.object(Git, "gh", side_effect=SquadError("boom")):
            with self.assertRaises(SquadError):
                start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(self.removed, ["release"] * 2)   # start (before and after)

    def test_package_json_bumped(self):
        (self.host / "package.json").write_text('{\n  "name": "api",\n  "version": "0.0.0"\n}\n', encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: pkg")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        self.accepted()
        start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(json.loads((self.host / "package.json").read_text(encoding="utf-8"))["version"], "0.1.0")

    def test_marketplace_without_plugin_folders_is_single_repo(self):
        market = {"name": "m", "plugins": [{"name": "api", "source": "./"}]}
        (self.host / ".claude-plugin").mkdir()
        (self.host / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market), encoding="utf-8")
        (self.host / ".claude-plugin" / "plugin.json").write_text('{"name": "api"}', encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: market")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        self.accepted()
        self.assertEqual(start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api"), {"version": "v0.1.0", "pr": 7})

    def test_a_sub_tasks_feature_claims_its_rows(self):
        # Catches: release attributing a hand-split group's Files to the feature, so a CANNOT_CHECK
        # row lands in a wrong plugin's Not verified alongside the sub-task's plugin.
        market = {"name": "m", "plugins": [{"name": n, "source": f"./{n}"} for n in ("x", "y")]}
        (self.host / ".claude-plugin").mkdir()
        (self.host / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market), encoding="utf-8")
        for name in ("x", "y"):
            (self.host / name / ".claude-plugin").mkdir(parents=True)
            (self.host / name / ".claude-plugin" / "plugin.json").write_text(f'{{"name": "{name}"}}', encoding="utf-8")
            (self.host / name / "f.go").write_text(f"package {name}\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "feat: market")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        feature = self.board.call("add", "feature", "F", "--repo", "sandbox/api")["key"]
        group = self.board.call("add", "task", "G", "--parent", feature, "--repo", "sandbox/api",
                                "--file", "modify:y/f.go")["key"]
        sub = self.board.call("add", "task", "S", "--parent", group, "--repo", "sandbox/api",
                              "--file", "modify:x/f.go")["key"]
        self.board.move_status(sub, "done")
        self.board.move_status(feature, "done")
        self.accepted([(f"{feature}.1", "CANNOT_CHECK", "accepted: reason", "", "", "F criterion")])
        start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        x_notes = (self.host / "x" / "CHANGELOG.md").read_text(encoding="utf-8")
        y_notes = (self.host / "y" / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"### Not verified\n\n- {feature}.1: F criterion (reason)", x_notes)
        self.assertNotIn("### Not verified", y_notes)

    def test_finish_refuses_without_release(self):
        with self.assertRaises(SquadError) as ctx:
            finish(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: no release in progress")

    def test_nothing_to_release(self):
        self.accepted()
        git(self.host, "tag", "v0.1.0")
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: nothing to release")

    def test_suite_fail_stops_before_any_push(self):
        self.accepted()
        self.suite.stop()
        with mock.patch.object(start_use, "full_suite", return_value=(False, "go test ./...: FAIL")):
            with self.assertRaises(SquadError) as ctx:
                start(wiring.release_ports(self.sq, self.board), self.sq, "sandbox/api")
        self.suite.start()
        self.assertIn("full suite failed", str(ctx.exception))
        self.assertEqual(self.gh_calls, [])
        self.assertNotIn("release", git(self.host, "log", "-1", "--format=%s"))

    def test_a_failing_lint_command_fails_the_full_suite(self):
        # Catches: a linter moved from `verify` to `lint` no longer run before a release.
        self.accepted()
        sq = dataclasses.replace(self.sq, apps=[
            {"path": "sandbox/api", "verify": ["go test ./..."], "lint": [{"run": "golangci-lint run", "paths": ["x"]}]}])
        passed, failed = {"ok": True, "exit": 0, "tail": ""}, {"ok": False, "exit": 3, "tail": ""}
        jobs = FakeJobs(job_results=[{}, passed, failed])   # the slot, verify, lint
        ports = dataclasses.replace(wiring.release_ports(sq, self.board), containers=mock.Mock(wraps=FakeContainers(),
                                    remove_group=mock.Mock()), jobs=jobs, images=mock.Mock())
        self.suite.stop()
        try:
            with self.assertRaises(SquadError) as ctx:
                start(ports, sq, "sandbox/api")
        finally:
            self.suite.start()
        self.assertEqual([args[-1] for _, _, args in jobs.job_calls[1:]], ["go test ./...", "golangci-lint run"])
        self.assertIn("full suite failed, nothing released: go test ./...: ok; golangci-lint run: FAIL exit 3",
                      str(ctx.exception))
        self.assertEqual(self.gh_calls, [])

    def test_cli(self):
        self.accepted()
        code, out, err = run_cli(self.root, "release", "sandbox/api")
        self.assertEqual((code, out.strip()), (0, "sandbox/api v0.1.0: PR #7 open; merge it on GitHub, then "
                                                  "'omi_squad.py release finish sandbox/api'"), err)
        code, out, err = run_cli(self.root, "release", "finish")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
