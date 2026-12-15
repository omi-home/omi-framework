"""Plugin units of a marketplace repo: per-plugin versions, CHANGELOGs and tags, on real git; gh and the full
suite patched."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, git, make_repo, make_root, run_cli, write_acceptance
from omi_squad.entry import wiring
from omi_squad.release.use_cases import start as start_use
from omi_squad.release.use_cases.finish import finish
from omi_squad.release.use_cases.start import start
from omi_squad.shared.domain.paths import hub_path
from omi_squad.shared.adapters.docker import volumes as docker_volumes
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.domain.errors import SquadError

SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"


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
        self.suite = mock.patch.object(start_use, "full_suite", return_value=(True, "suite: ok"))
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
        data = start(wiring.release_ports(self.sq, self.board), self.sq, "fw")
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
        self.assertEqual(finish(wiring.release_ports(self.sq, self.board), self.sq, "fw")["units"], data["units"])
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
        self.assertEqual(start(wiring.release_ports(self.sq, self.board), self.sq, "fw")["units"],
                         [{"name": "a", "version": "0.5.2", "tag": "v0.5.2"}])

    def test_nothing_to_release(self):
        self.accepted()
        git(self.host, "tag", "b-v0.3.0"); git(self.host, "tag", "c-v0.0.1")
        with self.assertRaises(SquadError) as ctx:
            start(wiring.release_ports(self.sq, self.board), self.sq, "fw")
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
        start(wiring.release_ports(self.sq, self.board), self.sq, "fw")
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
        start(wiring.release_ports(self.sq, self.board), self.sq, "fw")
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
        self.assertEqual(start(wiring.release_ports(self.sq, self.board), self.sq, "fw")["units"],
                         [{"name": "b", "version": "0.2.1", "tag": "b-v0.2.1"}])

    def test_plain_tags_follow_the_version_not_the_order(self):
        market = {"name": "m", "plugins": [{"name": n, "source": f"./{n}"} for n in ("c", "a", "b")]}
        (self.host / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market), encoding="utf-8")
        (self.host / "a" / "z.py").write_text("z\n", encoding="utf-8")
        git(self.host, "add", "-A"); git(self.host, "commit", "-q", "-m", "fix(a): z")
        subprocess.run(["git", "-C", str(self.host), "push", "-q", str(hub_path(self.sq, "fw")), "develop"],
                       check=True)
        self.accepted()
        self.assertEqual(start(wiring.release_ports(self.sq, self.board), self.sq, "fw")["units"],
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


if __name__ == "__main__":
    unittest.main()
