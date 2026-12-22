"""criteria_for: acceptance criteria from a feature's linked spec, else its plan; criteria.md's line format."""
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.adapters.report_files import write_criteria
from omi_squad.quality.domain.criteria import criteria_for


class CriteriaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/plans").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def read(self, rel: str) -> str | None:
        """A linked document's text, None when it is not a file (as the report files adapter reads it)."""
        path = self.root / rel
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def test_acceptance_criteria_bullets_have_ordered_ids(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Acceptance criteria\n- First criterion\n- Second criterion\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(feature, self.read)
        self.assertEqual([row["id"] for row in rows], ["OMI-9.1", "OMI-9.2"])
        self.assertEqual([row["text"] for row in rows], ["First criterion", "Second criterion"])

    def test_success_and_goals_are_used_when_acceptance_missing(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Success\nThe product works correctly.\n\n## Goals\n- First goal\n- Second goal\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        rows = criteria_for(feature, self.read)
        self.assertEqual([r["text"] for r in rows], ["The product works correctly.", "First goal", "Second goal"])
        self.assertEqual([r["source"] for r in rows],
                         ["docs/specs/test.md:Success", "docs/specs/test.md:Goals", "docs/specs/test.md:Goals"])

    def test_missing_spec_uses_plan_goal_and_global_constraints(self):
        (self.root / "docs/plans/test.md").write_text(
            "**Goal:** Deliver the feature.\n\n## Global Constraints\n- Preserve compatibility\n",
            encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "none (not written)"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        rows = criteria_for(feature, self.read)
        self.assertEqual([r["text"] for r in rows], ["Deliver the feature.", "Preserve compatibility"])

    def test_wrapped_bullet_is_one_criterion(self):
        # Catches: a criterion cut at its first line, so quality control checks half a sentence.
        (self.root / "docs/specs/test.md").write_text(
            "## Acceptance criteria\n- First part\n  second part\n    third part\n- Next\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        self.assertEqual([r["text"] for r in criteria_for(feature, self.read)],
                         ["First part second part third part", "Next"])

    def test_blank_line_and_paragraph_end_a_bullet(self):
        (self.root / "docs/specs/test.md").write_text(
            "## Acceptance criteria\n- Only this\n\n  A paragraph\nUnindented\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"}]}
        self.assertEqual([r["text"] for r in criteria_for(feature, self.read)], ["Only this"])

    def test_plan_acceptance_criteria_win_over_goal(self):
        (self.root / "docs/plans/test.md").write_text(
            "**Goal:** Deliver.\n\n## Acceptance criteria\n- It runs\n- It stops\n\n"
            "## Global Constraints\n- Preserve compatibility\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "none"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        rows = criteria_for(feature, self.read)
        self.assertEqual([r["text"] for r in rows], ["It runs", "It stops"])
        self.assertEqual(rows[0]["source"], "docs/plans/test.md:Acceptance criteria")

    def test_no_written_criteria_fallback(self):
        feature = {"key": "OMI-9", "links": []}
        self.assertEqual(criteria_for(feature, self.read)[0]["text"], "no written criteria")

    def test_write_criteria_format(self):
        path = self.root / "criteria.md"
        write_criteria(path, [{"id": "OMI-9.1", "text": "Works", "source": "spec.md:Acceptance criteria"}])
        self.assertEqual(path.read_text(encoding="utf-8"), "- OMI-9.1: Works (from spec.md:Acceptance criteria)\n")


if __name__ == "__main__":
    unittest.main()
