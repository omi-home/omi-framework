import tempfile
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
    def test_only_done_feature_with_task_commit_after_last_tag(self):
        with tempfile.TemporaryDirectory() as temp:
            host = make_repo(Path(temp) / "repo")
            git(host, "tag", "v1.0.0")
            (host / "task.txt").write_text("merged task\n", encoding="utf-8")
            git(host, "add", "task.txt")
            git(host, "commit", "-q", "-m", "task merged")

            feature = {"key": "OMI-9", "kind": "feature", "repo": "repo", "status": "done", "links": []}
            task = {"key": "OMI-10", "kind": "task", "repo": "repo", "parent": "OMI-9",
                    "status": "done", "stage": "done"}
            board = SimpleNamespace(call=lambda *args, **kwargs: [feature, task])
            squad = SimpleNamespace(root=Path(temp))
            self.assertEqual(features_since(squad, board, "repo"), [feature])


if __name__ == "__main__":
    unittest.main()
