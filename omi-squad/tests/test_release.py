"""release / release finish on real git (bare origin, hub, host repo); gh and the full suite patched."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, git, make_repo, make_root, run_cli
from omi_squad import config, hub, release
from omi_squad.board import Board
from omi_squad.config import SquadError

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
        self.sq = config.load(self.root)
        hub_dir = hub.hub_path(self.root, "sandbox/api")
        hub_dir.parent.mkdir(parents=True)
        subprocess.run(["git", "clone", "-q", "--bare", str(self.host), str(hub_dir)], check=True)
        self.board = Board(self.root, SCRIPT)
        self.done = self.board.call("add", "task", "B", "--repo", "sandbox/api")["key"]
        self.board.move_stage(self.done, "done")
        self.gh = mock.patch.object(release, "run_gh", side_effect=self.fake_gh)
        self.suite = mock.patch.object(release, "full_suite", return_value=(True, "go test ./...: ok"))
        self.gh_calls = []
        self.gh.start(); self.suite.start()

    def tearDown(self):
        self.gh.stop(); self.suite.stop()
        self._tmp.cleanup()

    def fake_gh(self, repo, *args):
        self.gh_calls.append(args)
        if args[:2] == ("pr", "create"):
            return "https://github.com/o/r/pull/7"
        if args[:2] == ("pr", "view"):
            return json.dumps({"state": self.pr_state})
        raise AssertionError(args)

    def user_merges(self):
        """The user merges the release PR on GitHub: a merge commit of develop into main on origin."""
        scratch = Path(self._tmp.name) / "scratch"
        subprocess.run(["git", "clone", "-q", "-b", "main", str(self.origin), str(scratch)], check=True)
        git(scratch, "config", "user.name", "u"); git(scratch, "config", "user.email", "u@localhost")
        git(scratch, "merge", "-q", "--no-ff", "-m", "Merge pull request #7", "origin/develop")
        git(scratch, "push", "-q", "origin", "main")

    def test_start_and_finish(self):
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
        self.assertEqual(git(hub.hub_path(self.root, "sandbox/api"), "rev-parse", "develop"),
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

    def test_package_json_bumped(self):
        (self.host / "package.json").write_text('{\n  "name": "api",\n  "version": "0.0.0"\n}\n', encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix: pkg")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub.hub_path(self.root, "sandbox/api")),
                        "develop"], check=True)
        release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(json.loads((self.host / "package.json").read_text(encoding="utf-8"))["version"], "0.1.0")

    def test_finish_refuses_without_release(self):
        with self.assertRaises(SquadError) as ctx:
            release.finish(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: no release in progress")

    def test_nothing_to_release(self):
        git(self.host, "tag", "v0.1.0")
        with self.assertRaises(SquadError) as ctx:
            release.start(self.sq, self.board, "sandbox/api")
        self.assertEqual(str(ctx.exception), "sandbox/api: nothing to release")

    def test_suite_fail_stops_before_any_push(self):
        self.suite.stop()
        with mock.patch.object(release, "full_suite", return_value=(False, "go test ./...: FAIL")):
            with self.assertRaises(SquadError) as ctx:
                release.start(self.sq, self.board, "sandbox/api")
        self.suite.start()
        self.assertIn("full suite failed", str(ctx.exception))
        self.assertEqual(self.gh_calls, [])
        self.assertNotIn("release", git(self.host, "log", "-1", "--format=%s"))

    def test_cli(self):
        code, out, err = run_cli(self.root, "release", "sandbox/api")
        self.assertEqual((code, out.strip()), (0, "sandbox/api v0.1.0: PR #7 open; merge it on GitHub, then "
                                                  "'omi_squad.py release finish sandbox/api'"), err)
        code, out, err = run_cli(self.root, "release", "finish")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
