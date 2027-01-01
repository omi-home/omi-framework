"""criteria_for: acceptance criteria from a feature's linked spec, else its plan; criteria.md's line format."""
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.adapters.report_files import write_criteria
from omi_squad.quality.domain.criteria import criteria_for, merge_equal, with_deleted_rows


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

    def test_plan_acceptance_criteria_come_before_the_spec(self):
        # Catches: a plan that covers part of its spec checked against the whole spec's list (OMI-632).
        (self.root / "docs/specs/test.md").write_text("## Acceptance criteria\n- Whole spec\n", encoding="utf-8")
        (self.root / "docs/plans/test.md").write_text(
            "**Goal:** Deliver.\n\n## Acceptance criteria\n- Only this part\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        rows = criteria_for(feature, self.read)
        self.assertEqual([(r["text"], r["source"]) for r in rows],
                         [("Only this part", "docs/plans/test.md:Acceptance criteria")])

    def test_spec_comes_before_the_plan_goal(self):
        (self.root / "docs/specs/test.md").write_text("## Acceptance criteria\n- From the spec\n", encoding="utf-8")
        (self.root / "docs/plans/test.md").write_text("**Goal:** Deliver.\n", encoding="utf-8")
        feature = {"key": "OMI-9", "links": [{"kind": "spec", "target": "docs/specs/test.md"},
                                                {"kind": "plan", "target": "docs/plans/test.md"}]}
        self.assertEqual([r["text"] for r in criteria_for(feature, self.read)], ["From the spec"])

    def test_merge_equal_keeps_the_first_of_each_source_and_text(self):
        # Catches: a criterion two features share checked twice, a same text of another source dropped, or the
        # features of a merged row lost (OMI-651).
        def row(id_, text, source):
            return {"id": id_, "feature": id_.rsplit(".", 1)[0], "text": text, "source": source}
        rows = [row("OMI-1.1", "Works", "spec.md:Acceptance criteria"),
                row("OMI-1.2", "Stops", "spec.md:Acceptance criteria"),
                row("OMI-2.1", "Works", "spec.md:Acceptance criteria"),
                row("OMI-2.2", "Works", "plan.md:Acceptance criteria"),
                row("OMI-3.1", "Works", "spec.md:Acceptance criteria"),
                row("OMI-4.1", "no written criteria", "none"),
                row("OMI-5.1", "no written criteria", "none")]
        merged = merge_equal(rows)
        self.assertEqual([(r["id"], r["feature"], r["features"]) for r in merged], [
            ("OMI-1.1", "OMI-1", ["OMI-1", "OMI-2", "OMI-3"]), ("OMI-1.2", "OMI-1", ["OMI-1"]),
            ("OMI-2.2", "OMI-2", ["OMI-2"]), ("OMI-4.1", "OMI-4", ["OMI-4"]), ("OMI-5.1", "OMI-5", ["OMI-5"])])
        self.assertNotIn("features", rows[0])   # the input rows stay as they were

    def test_no_written_criteria_fallback(self):
        feature = {"key": "OMI-9", "links": []}
        self.assertEqual(criteria_for(feature, self.read)[0]["text"], "no written criteria")

    def test_write_criteria_format(self):
        path = self.root / "criteria.md"
        write_criteria(path, [{"id": "OMI-9.1", "text": "Works", "source": "spec.md:Acceptance criteria"}])
        self.assertEqual(path.read_text(encoding="utf-8"), "- OMI-9.1: Works (from spec.md:Acceptance criteria)\n")

    def test_a_deleted_features_row_gives_its_id_to_the_same_text(self):
        # Catches: a deleted feature's PASS row not counting for the other feature that shares its criterion.
        source = "docs/specs/s.md:Acceptance criteria"
        criteria = [{"id": "OMI-2.1", "feature": "OMI-2", "text": "It runs", "source": source},
                    {"id": "OMI-3.1", "feature": "OMI-3", "text": "It runs", "source": source}]
        rows = [{"id": "OMI-1.1", "text": "", "result": "PASS"}]
        got = with_deleted_rows(criteria, rows, {"OMI-2", "OMI-3"},
                                {"OMI-1.1": "It  runs"}, {"OMI-1.1": source})
        self.assertEqual([(r["id"], r["feature"], r["text"]) for r in got],
                         [("OMI-1.1", "OMI-2", "It runs"), ("OMI-3.1", "OMI-3", "It runs")])
        self.assertEqual(criteria[0]["id"], "OMI-2.1")

    def test_a_row_with_no_text_gives_no_id(self):
        source = "docs/specs/s.md:Acceptance criteria"
        criteria = [{"id": "OMI-2.1", "feature": "OMI-2", "text": "It runs", "source": source},
                    {"id": "OMI-2.2", "feature": "OMI-2", "text": "", "source": source}]
        rows = [{"id": "OMI-1.1", "text": "", "result": "PASS"}]
        got = with_deleted_rows(criteria, rows, {"OMI-2"}, {}, {"OMI-1.1": source})
        self.assertEqual([r["id"] for r in got], ["OMI-2.1", "OMI-2.2"])

    def test_the_same_text_of_another_source_gives_no_id(self):
        source = "docs/specs/s.md:Acceptance criteria"
        criteria = [{"id": "OMI-2.1", "feature": "OMI-2", "text": "It runs", "source": source}]
        rows = [{"id": "OMI-1.1", "text": "It runs", "result": "PASS"}]
        got = with_deleted_rows(criteria, rows, {"OMI-2"}, {},
                                {"OMI-1.1": "docs/specs/other.md:Acceptance criteria"})
        self.assertEqual([r["id"] for r in got], ["OMI-2.1"])

    def test_a_fallback_row_gives_no_id(self):
        criteria = [{"id": "OMI-2.1", "feature": "OMI-2", "text": "no written criteria", "source": "none"}]
        rows = [{"id": "OMI-1.1", "text": "no written criteria", "result": "PASS"}]
        self.assertEqual([r["id"] for r in
                          with_deleted_rows(criteria, rows, {"OMI-2"}, {}, {"OMI-1.1": "none"})], ["OMI-2.1"])
        self.assertEqual([r["id"] for r in
                          with_deleted_rows(criteria, rows, {"OMI-2"}, {}, {})], ["OMI-2.1"])

    def test_a_criterion_with_its_own_row_keeps_its_id(self):
        source = "docs/specs/s.md:Acceptance criteria"
        criteria = [{"id": "OMI-1.1", "feature": "OMI-1", "text": "It runs", "source": source},
                    {"id": "OMI-2.1", "feature": "OMI-2", "text": "It runs", "source": source}]
        rows = [{"id": "OMI-1.1", "text": "It runs", "result": "PASS"},
                {"id": "OMI-8.1", "text": "It runs", "result": "PASS"}]
        got = with_deleted_rows(criteria, rows, {"OMI-1", "OMI-2"}, {}, {r["id"]: source for r in rows})
        self.assertEqual([r["id"] for r in got], ["OMI-1.1", "OMI-8.1"])


if __name__ == "__main__":
    unittest.main()
