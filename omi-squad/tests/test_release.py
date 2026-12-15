"""release / release finish on real git (bare origin, hub, host repo); gh and the full suite patched."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, git, make_repo, make_root, run_cli, write_acceptance
from omi_squad import release
from omi_squad.entry import wiring
from omi_squad.quality.use_cases.accept import require_accepted
from omi_squad.quality.use_cases.quality_control import run as quality_run
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import SquadError

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
SETTING = {"version": 1, "skills": {"apps": [{"path": "sandbox/api", "stack": "go", "verify": ["go test ./..."]}]}}


class Versions(unittest.TestCase):
    def test_next_version(self):
        cases = [
            (None, ["fix: a"], [""], "v0.0.1"),
            ("v1.2.3", ["feat: a", "fix: b"], ["", ""], "v1.3.0"),
            ("v1.2.3", ["fix(api): a"], [""], "v1.2.4"),
            ("v1.2.3", ["feat!: a"], [""], "v2.0.0"),
            ("v1.2.3", ["fix: a"], ["BREAKING CHANGE: x"], "v2.0.0"),
            ("v1.2.3", ["chore: a"], [""], "v1.2.4"),
        ]
        for last, subjects, bodies, expected in cases:
            with self.subTest(subjects=subjects, bodies=bodies):
                self.assertEqual(release.next_version(last, subjects, bodies), expected)

    def test_changelog_groups(self):
        text = release.changelog("v0.2.0", ["feat(api): orders list", "fix: crash on empty", "chore: deps",
                                            "chore(release): v0.1.0"], "2026-12-05")
        self.assertEqual(text, "## v0.2.0 (2026-12-05)\n\n### Features\n\n- orders list\n\n### Fixes\n\n"
                               "- crash on empty\n\n### Other\n\n- deps\n")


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
        self.suite = mock.patch.object(release, "full_suite", return_value=(True, "go test ./...: ok"))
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
            release.start(self.sq, self.board, "sandbox/api")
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
        data = release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})

    def test_start_refuses_with_older_sha(self):
        _, sha = self.accepted()
        (self.host / "c.go").write_text("package a\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: c")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "sandbox/api")
        self.assertIn("quality-control sandbox/api", str(ctx.exception))

    def test_start_refuses_with_unaccepted_cannot_check(self):
        key, sha = self.accepted([("OMI-1.1", "PASS", "ran it", "", ""),
                                  ("OMI-1.2", "CANNOT_CHECK", "no browser", "", "")])
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "sandbox/api")
        self.assertIn("quality-control sandbox/api", str(ctx.exception))

    def test_start_proceeds_when_accepted_and_notes_not_verified(self):
        key, sha = self.accepted([("OMI-1.1", "PASS", "ran it", "", ""),
                                  ("OMI-1.2", "CANNOT_CHECK", "accepted: skipped by hand", "", "")])
        # The criterion text for the notes comes from criteria.md next to the report.
        folder = self.root / ".omi" / "squad" / "runs" / key
        (folder / "criteria.md").write_text("- OMI-1.2: Settings list works (from docs/specs/s.md:Acceptance criteria)\n",
                                             encoding="utf-8")
        data = release.start(self.sq, self.board, "sandbox/api")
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

    def test_start_proceeds_with_empty_report_for_sha(self):
        # F5: a release with no finished features: quality-control wrote an empty report for this sha.
        self.accepted(rows=[])
        data = release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(data, {"version": "v0.1.0", "pr": 7})

    def test_start_and_finish(self):
        self.accepted()
        data = release.start(self.sq, self.board, "sandbox/api")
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
            release.finish(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: release PR #7 is not merged yet")

        self.user_merges()
        self.pr_state = "MERGED"
        self.assertEqual(release.finish(self.sq, self.board, "sandbox/api"), {"version": "v0.1.0", "tag": "v0.1.0"})
        self.assertEqual(git(self.origin, "rev-parse", "v0.1.0^{commit}"), git(self.origin, "rev-parse", "main"))
        self.assertEqual(git(self.origin, "rev-parse", "develop"), git(self.origin, "rev-parse", "main"))
        self.assertEqual({m["name"]: m["state"] for m in self.board.call("milestone", "list")}["v0.1.0"], "closed")
        self.assertFalse((self.root / ".omi" / "squad" / "release-sandbox--api.json").exists())
        self.assertEqual(self.removed, ["release"] * 4)   # start (before and after), the refused finish, the finish

    def test_start_refused_while_an_item_waits_for_main(self):
        # Catches: a release cut while an item stopped at findings still waits for main (it left stage review).
        waiting = self.board.call("add", "task", "W", "--repo", "sandbox/api")["key"]
        self.board.move_stage(waiting, "waiting")
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "sandbox/api")
        self.assertIn(waiting, str(ctx.exception))
        self.assertIn("wait", str(ctx.exception))

    def test_slots_stopped_when_suite_fails(self):
        self.accepted()
        self.suite.stop()
        with mock.patch.object(release, "full_suite", return_value=(False, "FAIL")):
            with self.assertRaises(SquadError):
                release.start(self.sq, self.board, "sandbox/api")
        self.suite.start()
        self.assertEqual(self.removed, ["release"] * 2)   # start (before and after)

    def test_slots_stopped_on_error(self):
        self.accepted()
        with mock.patch.object(Git, "gh", side_effect=SquadError("boom")):
            with self.assertRaises(SquadError):
                release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(self.removed, ["release"] * 2)   # start (before and after)

    def test_package_json_bumped(self):
        (self.host / "package.json").write_text('{\n  "name": "api",\n  "version": "0.0.0"\n}\n', encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: pkg")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "sandbox/api")),
                        "develop"], check=True)
        self.accepted()
        release.start(self.sq, self.board, "sandbox/api")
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
        self.assertEqual(release.start(self.sq, self.board, "sandbox/api"), {"version": "v0.1.0", "pr": 7})

    def test_finish_refuses_without_release(self):
        with self.assertRaises(SquadError) as ctx:
            release.finish(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: no release in progress")

    def test_nothing_to_release(self):
        self.accepted()
        git(self.host, "tag", "v0.1.0")
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: nothing to release")

    def test_suite_fail_stops_before_any_push(self):
        self.accepted()
        self.suite.stop()
        with mock.patch.object(release, "full_suite", return_value=(False, "go test ./...: FAIL")):
            with self.assertRaises(SquadError) as ctx:
                release.start(self.sq, self.board, "sandbox/api")
        self.suite.start()
        self.assertIn("full suite failed", str(ctx.exception))
        self.assertEqual(self.gh_calls, [])
        self.assertNotIn("release", git(self.host, "log", "-1", "--format=%s"))

    def test_cli(self):
        self.accepted()
        code, out, err = run_cli(self.root, "release", "sandbox/api")
        self.assertEqual((code, out.strip()), (0, "sandbox/api v0.1.0: PR #7 open; merge it on GitHub, then "
                                                  "'omi_squad.py release finish sandbox/api'"), err)
        code, out, err = run_cli(self.root, "release", "finish")
        self.assertEqual(code, 1)


class PluginRelease(unittest.TestCase):
    """A multi-plugin repo: marketplace.json lists a (tag v0.5.1), b (tag b-v0.2.0) and c (no tag)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.root = make_root(tmp / "ws", {"version": 1, "skills": {"apps": []}})
        market = {"name": "m", "plugins": [{"name": n, "source": f"./{n}"} for n in ("a", "b", "c")]}
        files = {".claude-plugin/marketplace.json": json.dumps(market)}
        for name, version in (("a", "0.5.1"), ("b", "0.2.0"), ("c", "0.0.0")):
            files[f"{name}/.claude-plugin/plugin.json"] = json.dumps({"name": name, "version": version}, indent=2)
        self.host = make_repo(self.root / "fw", files)
        git(self.host, "tag", "v0.5.1"); git(self.host, "tag", "b-v0.2.0")
        git(self.host, "branch", "main")
        self.origin = tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        git(self.host, "remote", "add", "origin", str(self.origin))
        git(self.host, "push", "-q", "origin", "main", "develop", "--tags")
        for path, subject in (("b/x.py", "feat(b): x"), ("c/y.py", "fix(c): y")):
            (self.host / path).write_text("x\n", encoding="utf-8")
            git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", subject)
        self.sq = settings_file.load(self.root)
        hub_dir = hub_path(self.sq, "fw")
        hub_dir.parent.mkdir(parents=True)
        subprocess.run(["git", "clone", "-q", "--bare", str(self.host), str(hub_dir)], check=True)
        self.board = BoardClient(self.root, SCRIPT)
        self.done = self.board.call("add", "task", "B", "--repo", "fw")["key"]
        self.board.move_stage(self.done, "done")
        self.gh_calls = []
        self.gh = mock.patch.object(Git, "gh", side_effect=self.fake_gh)
        self.suite = mock.patch.object(release, "full_suite", return_value=(True, "suite: ok"))
        self.remove = mock.patch.object(docker_volumes, "remove_group")
        self.gh.start(); self.suite.start(); self.remove.start()

    def tearDown(self):
        self.gh.stop(); self.suite.stop(); self.remove.stop()
        self._tmp.cleanup()

    def fake_gh(self, repo, *args):
        self.gh_calls.append(args)
        if args[:2] == ("pr", "create"):
            return "https://github.com/o/r/pull/9"
        if args[:2] == ("pr", "view"):
            return json.dumps({"state": "MERGED"})
        raise AssertionError(args)

    def version(self, name):
        return json.loads((self.host / name / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]

    def accepted(self):
        key = self.board.call("add", "chore", "Quality control before release of fw",
                              "--repo", "fw", "--level", "high")["key"]
        self.board.call("label", key, "quality-control")
        sha = git(hub_path(self.sq, "fw"), "rev-parse", "develop")
        write_acceptance(self.root, key, sha, [("OMI-1.1", "PASS", "ran it", "", "")])
        return key

    def test_start_and_finish(self):
        self.accepted()
        data = release.start(self.sq, self.board, "fw")
        self.assertEqual(data, {"units": [{"name": "b", "version": "0.3.0", "tag": "b-v0.3.0"},
                                          {"name": "c", "version": "0.0.1", "tag": "c-v0.0.1"}], "pr": 9})
        self.assertEqual((self.version("a"), self.version("b"), self.version("c")), ("0.5.1", "0.3.0", "0.0.1"))
        self.assertFalse((self.host / "a" / "CHANGELOG.md").exists())
        self.assertIn("- x", (self.host / "b" / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertTrue((self.host / "c" / "CHANGELOG.md").read_text(encoding="utf-8").startswith("## 0.0.1 ("))
        self.assertEqual(git(self.origin, "log", "-1", "--format=%s", "develop"), "chore(release): b 0.3.0, c 0.0.1")
        create = [c for c in self.gh_calls if c[:2] == ("pr", "create")][0]
        self.assertEqual(create[create.index("--title") + 1], "release b 0.3.0 + c 0.0.1")
        milestones = {m["name"]: m["state"] for m in self.board.call("milestone", "list")}
        self.assertEqual((milestones.get("b 0.3.0"), milestones.get("c 0.0.1")), ("open", "open"))
        self.assertIsNone(self.board.show(self.done)["milestone"])

        scratch = Path(self._tmp.name) / "scratch"
        subprocess.run(["git", "clone", "-q", "-b", "main", str(self.origin), str(scratch)], check=True)
        git(scratch, "config", "user.name", "u"); git(scratch, "config", "user.email", "u@localhost")
        git(scratch, "merge", "-q", "--no-ff", "-m", "Merge pull request #9", "origin/develop")
        git(scratch, "push", "-q", "origin", "main")
        self.assertEqual(release.finish(self.sq, self.board, "fw")["units"], data["units"])
        main = git(self.origin, "rev-parse", "main")
        for tag in ("b-v0.3.0", "c-v0.0.1"):
            self.assertEqual(git(self.origin, "rev-parse", f"{tag}^{{commit}}"), main)
        self.assertEqual(git(self.origin, "tag", "--list", "v*"), "v0.5.1")
        self.assertEqual(git(self.origin, "rev-parse", "develop"), main)
        milestones = {m["name"]: m["state"] for m in self.board.call("milestone", "list")}
        self.assertEqual((milestones["b 0.3.0"], milestones["c 0.0.1"]), ("closed", "closed"))

        (self.host / "a" / "z.py").write_text("z\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix(a): z")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "fw")), "develop"],
                       check=True)
        self.accepted()
        self.assertEqual(release.start(self.sq, self.board, "fw")["units"],
                         [{"name": "a", "version": "0.5.2", "tag": "v0.5.2"}])

    def test_nothing_to_release(self):
        self.accepted()
        git(self.host, "tag", "b-v0.3.0"); git(self.host, "tag", "c-v0.0.1")
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "fw")
        self.assertEqual(str(ctx.exception), "fw: nothing to release")

    def test_not_verified_rows_only_in_their_unit(self):
        # Catches: every accepted CANNOT_CHECK row landing in every plugin's "Not verified" section
        # (the shared-suffix bug), instead of only the unit whose folder the criterion's feature touched.
        def feature_with(folder, title):
            key = self.board.call("add", "feature", title, "--repo", "fw")["key"]
            task = self.board.call("add", "task", title + " task", "--repo", "fw", "--parent", key)["key"]
            self.board.call("edit", task, "--file", f"modify:{folder}/x.py")
            self.board.move_status(key, "done")
            self.board.move_status(task, "done")
            return key

        fb = feature_with("b", "B feature")
        fc = feature_with("c", "C feature")
        key = self.board.call("add", "chore", "Quality control before release of fw",
                              "--repo", "fw", "--level", "high")["key"]
        self.board.call("label", key, "quality-control")
        sha = git(hub_path(self.sq, "fw"), "rev-parse", "develop")
        write_acceptance(self.root, key, sha, [
            (f"{fb}.1", "CANNOT_CHECK", "accepted: b reason", "", "", "B works"),
            (f"{fc}.1", "CANNOT_CHECK", "accepted: c reason", "", "", "C works"),
        ])
        release.start(self.sq, self.board, "fw")
        b_notes = (self.host / "b" / "CHANGELOG.md").read_text(encoding="utf-8")
        c_notes = (self.host / "c" / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("### Not verified", b_notes)
        self.assertIn(f"{fb}.1", b_notes)
        self.assertNotIn(f"{fc}.1", b_notes)
        self.assertIn(f"{fc}.1", c_notes)
        self.assertNotIn(f"{fb}.1", c_notes)

    def test_not_verified_unclaimed_rows_in_every_unit(self):
        # Catches (fix-1 #2 / fix-2 #2): an accepted row whose feature no unit claims (no done task
        # with Files under a unit folder) silently dropped from every CHANGELOG -- including when
        # every changed unit also has a claimed feature of its own.
        def feature_with(folder, title):
            key = self.board.call("add", "feature", title, "--repo", "fw")["key"]
            task = self.board.call("add", "task", title + " task", "--repo", "fw", "--parent", key)["key"]
            self.board.call("edit", task, "--file", f"modify:{folder}/x.py")
            self.board.move_status(key, "done")
            self.board.move_status(task, "done")
            return key

        fb = feature_with("b", "B feature")
        fc = feature_with("c", "C feature")
        fos = self.board.call("add", "feature", "Orphan", "--repo", "fw")["key"]
        self.board.move_status(fos, "done")
        key = self.board.call("add", "chore", "Quality control before release of fw",
                              "--repo", "fw", "--level", "high")["key"]
        self.board.call("label", key, "quality-control")
        sha = git(hub_path(self.sq, "fw"), "rev-parse", "develop")
        write_acceptance(self.root, key, sha, [
            (f"{fb}.1", "CANNOT_CHECK", "accepted: b reason", "", "", "B works"),
            (f"{fc}.1", "CANNOT_CHECK", "accepted: c reason", "", "", "C works"),
            (f"{fos}.1", "CANNOT_CHECK", "accepted: no files reason", "", "", "Orphan works"),
        ])
        release.start(self.sq, self.board, "fw")
        expected = {"b": (fb, fc), "c": (fc, fb)}
        for unit in ("b", "c"):
            notes = (self.host / unit / "CHANGELOG.md").read_text(encoding="utf-8")
            self.assertIn("### Not verified", notes)
            self.assertIn(f"{fos}.1", notes)          # unclaimed: in every changed unit
            self.assertIn(f"{expected[unit][0]}.1", notes)
            self.assertNotIn(f"{expected[unit][1]}.1", notes)   # claimed by the other unit only

    def test_base_is_plugin_json_when_ahead_of_tag(self):
        git(self.host, "tag", "-d", "b-v0.2.0"); git(self.host, "tag", "b-v0.1.2")
        git(self.host, "tag", "c-v0.0.1")
        (self.host / "b" / "w.py").write_text("w\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix(b): w")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "fw")), "develop"],
                       check=True)
        self.accepted()
        self.assertEqual(release.start(self.sq, self.board, "fw")["units"],
                         [{"name": "b", "version": "0.2.1", "tag": "b-v0.2.1"}])

    def test_plain_tags_follow_the_version_not_the_order(self):
        market = {"name": "m", "plugins": [{"name": n, "source": f"./{n}"} for n in ("c", "a", "b")]}
        (self.host / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market), encoding="utf-8")
        (self.host / "a" / "z.py").write_text("z\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix(a): z")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "fw")), "develop"],
                       check=True)
        self.accepted()
        self.assertEqual(release.start(self.sq, self.board, "fw")["units"],
                         [{"name": "c", "version": "0.0.1", "tag": "c-v0.0.1"},
                          {"name": "a", "version": "0.5.2", "tag": "v0.5.2"},
                          {"name": "b", "version": "0.3.0", "tag": "b-v0.3.0"}])

    def test_cli(self):
        self.accepted()
        code, out, err = run_cli(self.root, "release", "fw")
        self.assertEqual((code, out.strip()), (0, "fw: b 0.3.0, c 0.0.1: PR #9 open; merge it on GitHub, then "
                                                  "'omi_squad.py release finish fw'"), err)
        scratch = Path(self._tmp.name) / "scratch"
        subprocess.run(["git", "clone", "-q", "-b", "main", str(self.origin), str(scratch)], check=True)
        git(scratch, "config", "user.name", "u"); git(scratch, "config", "user.email", "u@localhost")
        git(scratch, "merge", "-q", "--no-ff", "-m", "Merge pull request #9", "origin/develop")
        git(scratch, "push", "-q", "origin", "main")
        code, out, err = run_cli(self.root, "release", "finish", "fw")
        self.assertEqual((code, out.strip()), (0, "fw: b 0.3.0, c 0.0.1: tagged on main, develop synced, "
                                                  "milestones closed"), err)


class ReleaseGroup(unittest.TestCase):
    """The release suite runs in the `release` group's gate container, removed when the release step ends."""

    def setUp(self):
        from fake_squad import FakeSquad
        self._tmp = tempfile.TemporaryDirectory()
        self.fake = FakeSquad(Path(self._tmp.name)).__enter__()
        key = self.fake.board.call("add", "chore", "Quality control before release of sandbox/api",
                                   "--repo", "sandbox/api", "--level", "high")["key"]
        self.fake.board.call("label", key, "quality-control")
        write_acceptance(self.fake.sq.root, key, git(self.fake.hub(), "rev-parse", "develop"),
                         [("OMI-1.1", "PASS", "ran it", "", "")])

    def tearDown(self):
        self.fake.__exit__(None, None, None)
        self._tmp.cleanup()

    def test_full_suite_uses_release_group_and_removes_it(self):
        # Catches: the suite exec'ing in a task's or slot container, or the release container left behind.
        self.fake.verify_plan.write_text("1")   # the suite fails: start stops before any push
        with self.assertRaises(SquadError) as ctx:
            release.start(self.fake.sq, self.fake.board, "sandbox/api")
        self.assertIn("full suite failed", str(ctx.exception))
        names = {name for name, _ in self.fake.calls}
        self.assertEqual(names, {self.fake.cname("release-ws-gate")})
        rms = self.fake.docker.named("rm")
        self.assertEqual(rms, [["docker", "rm", "-f", self.fake.cname("release-ws-gate")]])
        self.assertTrue(any("label=omi.task=release" in c for c in self.fake.docker.named("ps")))
        self.assertEqual(self.fake.docker.running, set())

    def test_start_clears_a_stale_release_group_first(self):
        # Catches: a release killed before its finally leaving its gate container, or its volume, to the next release.
        self.fake.verify_plan.write_text("1")   # the suite fails: start stops before any push
        with self.assertRaises(SquadError):
            release.start(self.fake.sq, self.fake.board, "sandbox/api")
        calls = self.fake.docker.calls
        volume = ["docker", "volume", "rm", docker_volumes.work_volume(self.fake.sq, "release")]
        first_clear = calls.index(volume)
        first_gate = next(i for i, c in enumerate(calls) if c[1] == "run" and "--name" in c)
        self.assertLess(first_clear, first_gate)

    def test_full_suite_uses_owner_group(self):
        # Catches: review-plan's suite sharing the release group and being killed by (or killing) a release.
        release.full_suite(self.fake.sq, "sandbox/api", owner="OMI-9")
        names = {name for name, _ in self.fake.calls}
        self.assertEqual(names, {self.fake.cname("omi-9-ws-gate")})
        self.fake.calls.clear()
        release.full_suite(self.fake.sq, "sandbox/api")
        self.assertEqual({name for name, _ in self.fake.calls}, {self.fake.cname("release-ws-gate")})

    def test_full_suite_logs_per_owner(self):
        # Catches: two suites (release and review-plan) overwriting one shared log.
        release.full_suite(self.fake.sq, "sandbox/api", owner="OMI-9")
        self.assertTrue(any("/runs/OMI-9-sandbox--api-1.log" in argv for _, argv in self.fake.calls))
        self.fake.calls.clear()
        release.full_suite(self.fake.sq, "sandbox/api")
        self.assertTrue(any("/runs/release-sandbox--api-1.log" in argv for _, argv in self.fake.calls))

    def test_full_suite_logs_one_per_command_and_names_failing_log(self):
        # Catches: two verify commands sharing one log, and a failure text that does not name the failing command's log.
        import dataclasses
        command = self.fake.sq.apps[0]["verify"][0]
        app = dict(self.fake.sq.apps[0], verify=[command, command])
        sq = dataclasses.replace(self.fake.sq, apps=[app])
        self.fake.verify_plan.write_text("1")   # the first command fails, the second passes
        ok, text = release.full_suite(sq, "sandbox/api")
        self.assertFalse(ok)
        argvs = [argv for _, argv in self.fake.calls if "verify" in argv]
        self.assertTrue(any("/runs/release-sandbox--api-1.log" in a for a in argvs))
        self.assertTrue(any("/runs/release-sandbox--api-2.log" in a for a in argvs))
        self.assertIn("release-sandbox--api-1.log", text)
        self.assertNotIn("release-sandbox--api-2.log", text.split("\n")[1])

    def test_full_suite_runs_object_entries_by_command(self):
        # Catches: a dict entry passed to gate_job verify instead of its command.
        import dataclasses
        app = dict(self.fake.sq.apps[0], verify=[{"run": "echo one", "paths": ["a.go"]}, {"run": "echo two", "paths": ["web"]}, "echo three"])
        sq = dataclasses.replace(self.fake.sq, apps=[app])
        ok, text = release.full_suite(sq, "sandbox/api")
        self.assertTrue(ok)
        self.assertEqual(text.splitlines(), ["echo one: ok", "echo two: ok", "echo three: ok"])


if __name__ == "__main__":
    unittest.main()
