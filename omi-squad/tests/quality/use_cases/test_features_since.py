"""features_since: features in review or in QC, and done ones with a task merged after the release tag of the unit it touched."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from helpers import git, make_repo
from omi_squad.entry import wiring
from omi_squad.quality.use_cases.features_since import features_since, unreleased_tasks


def _since(p, sq):
    return features_since(p, "repo", unreleased_tasks(p, sq, "repo"))


class FeaturesSinceTests(unittest.TestCase):
    def test_only_tasks_merged_after_last_tag_qualify_their_features(self):
        with tempfile.TemporaryDirectory() as temp:
            host = make_repo(Path(temp) / "repo")
            root = Path(temp)
            git(host, "config", "user.name", "test")
            git(host, "config", "user.email", "test@localhost")
            (host / "before.txt").write_text("before release\n", encoding="utf-8")
            git(host, "add", "before.txt")
            git(host, "commit", "-q", "-m", "pre-release task")
            before_sha = git(host, "rev-parse", "HEAD")
            git(host, "tag", "v1.0.0")
            (host / "after.txt").write_text("after release\n", encoding="utf-8")
            git(host, "add", "after.txt")
            git(host, "commit", "-q", "-m", "post-release task")
            after_sha = git(host, "rev-parse", "HEAD")

            features = [{"key": key, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for key in ("OMI-9", "OMI-10", "OMI-11")]
            tasks = [{"key": "OMI-20", "kind": "task", "repo": "repo", "parent": "OMI-9",
                      "status": "done", "stage": "done"},
                     {"key": "OMI-21", "kind": "bug", "repo": "repo", "parent": "OMI-10",
                      "status": "done", "stage": "done"},
                     {"key": "OMI-22", "kind": "chore", "repo": "repo", "parent": "OMI-11",
                      "status": "done", "stage": "done"}]
            runs = root / ".omi/squad/runs"
            for task, sha in zip(tasks[:2], (before_sha, after_sha)):
                state = runs / task["key"] / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha},
                                             "repo": "repo"}), encoding="utf-8")

            board = SimpleNamespace(call=lambda *args, **kwargs: features + tasks)
            squad = SimpleNamespace(root=root)
            self.assertEqual(_since(wiring.quality_ports(squad, board), squad), [features[1]])

    def test_unreleased_tasks_lists_merges_after_tag(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host = make_repo(root / "repo")
            git(host, "config", "user.name", "test")
            git(host, "config", "user.email", "test@localhost")
            (host / "before.txt").write_text("b\n", encoding="utf-8")
            git(host, "add", "before.txt")
            git(host, "commit", "-q", "-m", "pre")
            before_sha = git(host, "rev-parse", "HEAD")
            git(host, "tag", "v1.0.0")
            (host / "after.txt").write_text("a\n", encoding="utf-8")
            git(host, "add", "after.txt")
            git(host, "commit", "-q", "-m", "post")
            after_sha = git(host, "rev-parse", "HEAD")
            tasks = [{"key": k, "kind": "task", "repo": "repo", "parent": "OMI-9", "status": "done"}
                     for k in ("OMI-20", "OMI-21")]
            for task, sha in zip(tasks, (before_sha, after_sha)):
                state = root / ".omi/squad/runs" / task["key"] / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha},
                                             "repo": "repo"}), encoding="utf-8")
            board = SimpleNamespace(call=lambda *args, **kwargs: tasks)
            squad = SimpleNamespace(root=root)
            self.assertEqual(unreleased_tasks(wiring.quality_ports(squad, board), squad, "repo"), [tasks[1]])

    def test_features_since_per_plugin_tag(self):
        # Catches: a merge touching omi-board's folder counted as released by omi-squad's later tag
        # (any unit's tag containing it), so an omi-board feature merged between the two tags was
        # never quality-checked.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host = make_repo(root / "repo", {
                ".claude-plugin/marketplace.json": json.dumps({"name": "m", "plugins": [
                    {"name": "omi-board", "source": "./omi-board"},
                    {"name": "omi-squad", "source": "./omi-squad"}]}),
                "omi-board/.claude-plugin/plugin.json": json.dumps({"name": "omi-board", "version": "1.0.0"}),
                "omi-squad/.claude-plugin/plugin.json": json.dumps({"name": "omi-squad", "version": "1.0.0"}),
            })

            def commit(path, text, tag=None):
                target = host / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
                git(host, "add", "-A")
                git(host, "commit", "-q", "-m", f"feat: {path}")
                sha = git(host, "rev-parse", "HEAD")
                if tag:
                    git(host, "tag", tag)
                return sha

            old_sha = commit("omi-board/old.py", "old\n", "omi-board-v1.0.0")
            board_sha = commit("omi-board/new.py", "new\n")
            commit("omi-squad/tool.py", "tool\n", "omi-squad-v1.0.0")
            after_sha = commit("omi-squad/other.py", "other\n")

            features = [{"key": key, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for key in ("OMI-old", "OMI-board", "OMI-squad")]
            tasks = [{"key": f"T-{name}", "kind": "task", "repo": "repo", "parent": f"OMI-{name}",
                      "status": "done", "stage": "done"}
                     for name in ("old", "board", "squad")]
            runs_dir = root / ".omi" / "squad" / "runs"
            for task, sha in zip(tasks, (old_sha, board_sha, after_sha)):
                state = runs_dir / task["key"] / "state.json"
                state.parent.mkdir(parents=True, exist_ok=True)
                state.write_text(json.dumps({"merge_result": {"kind": "merged", "detail": sha}}), encoding="utf-8")

            board = SimpleNamespace(call=lambda *args, **kwargs: features + tasks)
            squad = SimpleNamespace(root=root)
            self.assertEqual([f["key"] for f in _since(wiring.quality_ports(squad, board), squad)],
                             ["OMI-board", "OMI-squad"])

    def _marketplace(self, root):
        host = make_repo(root / "repo", {
            ".claude-plugin/marketplace.json": json.dumps({"name": "m", "plugins": [
                {"name": "omi-board", "source": "./omi-board"},
                {"name": "omi-squad", "source": "./omi-squad"}]}),
            "omi-board/.claude-plugin/plugin.json": json.dumps({"name": "omi-board", "version": "1.0.0"}),
            "omi-squad/.claude-plugin/plugin.json": json.dumps({"name": "omi-squad", "version": "1.0.0"}),
        })

        def commit(path, text, tag=None):
            target = host / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            git(host, "add", "-A")
            git(host, "commit", "-q", "-m", f"feat: {path}")
            sha = git(host, "rev-parse", "HEAD")
            if tag:
                git(host, "tag", tag)
            return sha

        return host, commit

    def _merged(self, root, task_key, sha, before=None):
        state = root / ".omi" / "squad" / "runs" / task_key / "state.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        merge = {"kind": "merged", "detail": sha}
        if before:
            merge["before_sha"] = before
        state.write_text(json.dumps({"merge_result": merge}), encoding="utf-8")

    def test_features_since_root_only_merge_released_by_any_tag(self):
        # Catches (fix-1 #3): a merge touching no plugin folder (root files only) listed forever
        # because no unit tag could ever release it.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host, commit = self._marketplace(root)
            root_sha = commit("README.md", "root only\n")
            commit("omi-board/x.py", "x\n", "omi-board-v1.0.0")
            commit("omi-squad/y.py", "y\n", "omi-squad-v1.0.0")
            after_sha = commit("README.md", "root again\n")
            features = [{"key": k, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for k in ("OMI-root", "OMI-root-after")]
            tasks = [{"key": f"T-{n}", "kind": "task", "repo": "repo", "parent": f"OMI-{n}",
                      "status": "done", "stage": "done"} for n in ("root", "root-after")]
            self._merged(root, "T-root", root_sha)
            self._merged(root, "T-root-after", after_sha)
            board = SimpleNamespace(call=lambda *a, **k: features + tasks)
            self.assertEqual([f["key"] for f in _since(wiring.quality_ports(SimpleNamespace(root=root), board), SimpleNamespace(root=root))],
                             ["OMI-root-after"])

    def test_features_since_uses_whole_task_range(self):
        # Catches (fix-1 #4): a task whose earlier commit touched omi-squad and whose tip commit
        # touches only omi-board. The `sha^` fallback sees one folder (omi-board), so omi-board's
        # tag (on the tip) releases the whole merge — the omi-squad part included. With the
        # recorded develop-before-ff the whole range is diffed (both folders touched): the
        # omi-squad part is unreleased (no omi-squad tag), so the feature stays listed.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host, commit = self._marketplace(root)
            base_sha = git(host, "rev-parse", "HEAD")
            commit("omi-squad/first.py", "first\n")
            tip_sha = commit("omi-board/fix.py", "fix\n", "omi-board-v1.0.0")
            features = [{"key": k, "kind": "feature", "repo": "repo", "status": "done", "links": []}
                        for k in ("OMI-range", "OMI-fallback")]
            tasks = [{"key": f"T-{n}", "kind": "task", "repo": "repo", "parent": f"OMI-{n}",
                      "status": "done", "stage": "done"} for n in ("range", "fallback")]
            self._merged(root, "T-range", tip_sha, before=base_sha)
            self._merged(root, "T-fallback", tip_sha)
            board = SimpleNamespace(call=lambda *a, **k: features + tasks)
            self.assertEqual([f["key"] for f in _since(wiring.quality_ports(SimpleNamespace(root=root), board), SimpleNamespace(root=root))],
                             ["OMI-range"])

    def test_features_since_takes_the_given_list(self):
        # Catches: features_since computing the unreleased tasks again instead of using the list it is given (F-158),
        # or deriving the parents from a rescan of the board (F-159).
        feature = {"key": "OMI-9", "kind": "feature", "status": "done"}
        other = {"key": "OMI-10", "kind": "feature", "status": "done"}
        p = SimpleNamespace(board=SimpleNamespace(call=lambda *a: [feature, other]))
        self.assertEqual(features_since(p, "repo", [{"key": "T-1", "parent": "OMI-10"}]), [other])
        self.assertEqual(features_since(p, "repo", []), [])

    def test_features_since_takes_in_review_in_qc_and_done(self):
        features = [{"key": key, "kind": "feature", "status": status}
                    for key, status in (("OMI-9", "in_review"), ("OMI-10", "in_qc"),
                                        ("OMI-11", "done"), ("OMI-12", "in_progress"))]
        tasks = [{"key": f"T-{i}", "kind": "task", "parent": f["key"], "status": "done"}
                 for i, f in enumerate(features)]
        calls = []

        def call(*args):
            calls.append(args)
            return features + tasks

        p = SimpleNamespace(board=SimpleNamespace(call=call))
        self.assertEqual(features_since(p, "repo", tasks), features[:3])
        self.assertEqual(calls, [("list", "--repo", "repo")])

    def test_a_merged_sub_task_counts_for_the_feature(self):
        # Catches: features_since taking the group above a merged sub-task as the owner, so no criteria are written.
        from pathlib import PurePosixPath
        feature = {"key": "OMI-9", "kind": "feature", "status": "done"}
        group = {"key": "OMI-10", "kind": "task", "status": "done", "parent": "OMI-9", "sub_tasks": ["OMI-11"]}
        sub = {"key": "OMI-11", "kind": "task", "status": "done", "parent": "OMI-10"}
        items = [feature, group, sub]
        p = SimpleNamespace(board=SimpleNamespace(call=lambda *a: items),
                            state=SimpleNamespace(merge_sha=lambda key: ("s1", None) if key == "OMI-11" else (None, None)),
                            release=SimpleNamespace(plugins=lambda host: None,
                                                    last_tag=lambda host, pattern: None),
                            git=SimpleNamespace(before=lambda host, sha, tag: False))
        sq = SimpleNamespace(root=PurePosixPath("/w"))
        self.assertEqual(_since(p, sq), [feature])

    def test_features_since_takes_in_review_and_in_qc_without_unreleased_work(self):
        features = [{"key": key, "kind": kind, "status": status}
                    for key, kind, status in (("OMI-9", "feature", "in_review"),
                                              ("OMI-10", "feature", "in_qc"),
                                              ("OMI-11", "feature", "done"),
                                              ("OMI-12", "feature", "in_progress"),
                                              ("OMI-13", "feature", "todo"),
                                              ("OMI-14", "epic", "in_review"))]
        tasks = [{"key": f"T-{i}", "kind": "task", "parent": f["key"], "status": "done"}
                 for i, f in enumerate(features)]
        calls = []

        def call(*args):
            calls.append(args)
            return features + tasks

        p = SimpleNamespace(board=SimpleNamespace(call=call))
        self.assertEqual(features_since(p, "repo", []), features[:2])
        self.assertEqual(features_since(p, "repo", tasks[3:5]), features[:2])
        self.assertEqual(calls, [("list", "--repo", "repo"), ("list", "--repo", "repo")])


class HostPathOnly(unittest.TestCase):
    def test_host_repo_is_a_path_value_passed_to_the_ports(self):
        # Catches: the use case building a concrete Path (file I/O in a use case) instead of handing the
        # workspace's `<root>/<repo>` to the release and git ports as it is.
        from pathlib import PurePosixPath
        seen = []
        feature = {"key": "OMI-9", "kind": "feature", "status": "done"}
        task = {"key": "OMI-20", "kind": "task", "status": "done", "parent": "OMI-9"}
        p = SimpleNamespace(board=SimpleNamespace(call=lambda *a: [feature, task]),
                            state=SimpleNamespace(merge_sha=lambda key: ("s1", None)),
                            release=SimpleNamespace(plugins=lambda host: seen.append(("plugins", host)),
                                                    last_tag=lambda host, pattern: seen.append(("tag", host))),
                            git=SimpleNamespace(before=lambda host, sha, tag: True))
        sq = SimpleNamespace(root=PurePosixPath("/w"))
        self.assertEqual(_since(p, sq), [feature])
        self.assertEqual(seen, [("plugins", PurePosixPath("/w/repo")), ("tag", PurePosixPath("/w/repo"))])
        self.assertEqual({type(host) for _, host in seen}, {PurePosixPath})


if __name__ == "__main__":
    unittest.main()
