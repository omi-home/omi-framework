import tempfile
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from helpers import git, make_repo
from omi_squad.quality import criteria_for, features_since, write_criteria


class CriteriaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/plans").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_acceptance_criteria_bullets_have_ordered_ids(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Acceptance criteria\n- First criterion\n- Second criterion\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([row["id"] for row in rows], ["OMI-9.1", "OMI-9.2"])
        self.assertEqual([row["text"] for row in rows], ["First criterion", "Second criterion"])

    def test_success_and_goals_are_used_when_acceptance_missing(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Success\nThe product works correctly.\n\n## Goals\n- First goal\n- Second goal\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([r["text"] for r in rows], ["The product works correctly.", "First goal", "Second goal"])
        self.assertEqual([r["source"] for r in rows],
                         ["docs/specs/test.md:Success", "docs/specs/test.md:Goals", "docs/specs/test.md:Goals"])

    def test_missing_spec_uses_plan_goal_and_global_constraints(self):
        (self.root / "docs/plans/test.md").write_text(
            "**Goal:** Deliver the feature.\n\n## Global Constraints\n- Preserve compatibility\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "none (not written)"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        rows = criteria_for(self.root, feature)
        self.assertEqual([r["text"] for r in rows], ["Deliver the feature.", "Preserve compatibility"])

    def test_no_written_criteria_fallback(self):
        feature = {"key": "OMI-9", "links": []}
        self.assertEqual(criteria_for(self.root, feature)[0]["text"], "no written criteria")

    def test_write_criteria_format(self):
        path = self.root / "criteria.md"
        write_criteria(path, [{"id": "OMI-9.1", "text": "Works", "source": "spec.md:Acceptance criteria"}])
        self.assertEqual(path.read_text(encoding="utf-8"), "- OMI-9.1: Works (from spec.md:Acceptance criteria)\n")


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
            self.assertEqual(features_since(squad, board, "repo"), [features[1]])


if __name__ == "__main__":
    unittest.main()
