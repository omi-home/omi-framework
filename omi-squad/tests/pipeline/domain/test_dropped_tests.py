"""The task-body marker that allows dropping tests, and the gate's refusal text for a net test loss."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.dropped_tests import allows_drop, hidden_refusal, refusal


class AllowsDrop(unittest.TestCase):
    def test_marker_with_reason_allows(self):
        # Catches: an explicit "may drop (reason)" in the task body not exempting the gate's test-drop check.
        self.assertTrue(allows_drop("**Tests:** may drop (feature removed)"))

    def test_marker_without_reason_does_not_allow(self):
        # Catches: a bare may-drop line with no reason waiving the gate's test-drop check.
        self.assertFalse(allows_drop("**Tests:** may drop"))

    def test_empty_body_does_not_allow(self):
        self.assertFalse(allows_drop(""))

    def test_marker_on_own_line_allows(self):
        # Catches: the marker quoted in a sentence exempting the drop check, when the plan only described
        # the syntax (the marker is a line of the task body, quoting it does not count).
        self.assertTrue(allows_drop("Some text.\n\n  **Tests:** may drop (feature removed)\n\nMore."))

    def test_marker_inside_sentence_does_not_allow(self):
        # Catches: a sentence mentioning the marker (with reason) in backticks counting as the marker line.
        self.assertFalse(allows_drop("adds `**Tests:** may drop (feature removed)` when the feature goes"))

    def test_placeholder_reason_does_not_allow(self):
        # Catches: the literal placeholder reason (the plan template's <reason>) counting as a real reason.
        self.assertFalse(allows_drop("**Tests:** may drop (<reason>)"))

    def test_none_body_does_not_allow(self):
        # Catches: gate passing a task whose body was never loaded (None) as if the marker were present.
        self.assertIs(False, allows_drop(None))


class Refusal(unittest.TestCase):
    def test_net_loss_text(self):
        # Catches: the gate passing a change that deleted test files (the OMI-330 shape).
        text = refusal({"removed": 48, "added": 0, "files": [
            {"path": "omi-board/tests/test_items.py", "removed": 44, "added": 0},
            {"path": "omi-board/tests/test_relations.py", "removed": 4, "added": 0}]})
        self.assertTrue(text.startswith("The gate refused the change: it removes 48 test definitions and adds 0."))
        self.assertIn("- omi-board/tests/test_items.py: -44 +0", text)
        self.assertIn("- omi-board/tests/test_relations.py: -4 +0", text)
        self.assertIn("Restore the tests at their new paths (a moved test keeps its assertions), "
                      "or ask main to allow it in the plan.", text)

    def test_no_net_loss_is_none(self):
        # Catches: a moved test (equal removed and added) refused as if tests had been dropped.
        self.assertIsNone(refusal({"removed": 2, "added": 2, "files": [
            {"path": "tests/test_a.py", "removed": 2, "added": 0},
            {"path": "tests/e2e/test_a.py", "removed": 0, "added": 2}]}))

    def test_assertion_loss_text(self):
        # Catches: an assertion dropped while moving a test (definition count held) passing the gate (OMI-334).
        text = refusal({"removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1, "files": [
            {"path": "tests/test_a.py", "removed": 1, "added": 1, "asserts_removed": 3, "asserts_added": 1},
            {"path": "tests/test_b.py", "removed": 0, "added": 0, "asserts_removed": 0, "asserts_added": 2}]})
        self.assertTrue(text.startswith("The gate refused the change:\nIt removes 3 assertion lines and adds 1."),
                        text)
        self.assertIn("- tests/test_a.py: -3 +1", text)
        self.assertNotIn("- tests/test_b.py:", text)
        self.assertIn("Restore the tests at their new paths (a moved test keeps its assertions), "
                      "or ask main to allow it in the plan.", text)

    def test_duplicate_text(self):
        # Catches: a copied test padding the definition count while padding nothing else passing the gate.
        text = refusal({"removed": 0, "added": 1, "asserts_removed": 0, "asserts_added": 2,
                        "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                        "files": []})
        self.assertTrue(text.startswith("The gate refused the change:\n- tests/test_a.py: test_b duplicates test_a"), text)
        self.assertLess(text.index("test_b duplicates test_a"), text.index("Remove or change each duplicate test."))
        self.assertLess(text.index("Remove or change each duplicate test."), text.index("Restore the tests"))
        self.assertIn("Restore the tests at their new paths (a moved test keeps its assertions), "
                      "or ask main to allow it in the plan.", text)

    def test_all_three_ordered(self):
        # Catches: the refusal lines out of order (definition, assertion, duplicate, restore) confusing the fix.
        text = refusal({"removed": 2, "added": 1, "asserts_removed": 3, "asserts_added": 1,
                        "duplicates": [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}],
                        "files": [{"path": "tests/test_a.py", "removed": 2, "added": 1,
                                   "asserts_removed": 3, "asserts_added": 1}]})
        positions = [text.index(s) for s in (
            "it removes 2 test definitions and adds 1.",
            "- tests/test_a.py: -2 +1",
            "It removes 3 assertion lines and adds 1.",
            "- tests/test_a.py: -3 +1",
            "- tests/test_a.py: test_b duplicates test_a",
            "Remove or change each duplicate test.",
            "Restore the tests")]
        self.assertEqual(positions, sorted(positions))

    def test_equal_assertions_and_no_duplicates_is_none(self):
        # Catches: a one-for-one assertion rewrite or a moved test with its assertions refused.
        self.assertIsNone(refusal({"removed": 2, "added": 2, "asserts_removed": 3, "asserts_added": 3,
                                   "duplicates": [], "files": [
                                       {"path": "tests/test_a.py", "removed": 2, "added": 0,
                                        "asserts_removed": 3, "asserts_added": 0},
                                       {"path": "tests/test_b.py", "removed": 0, "added": 2,
                                        "asserts_removed": 0, "asserts_added": 3}]}))

    def test_old_shape_counts_still_work(self):
        # Catches: a counts dict without the new keys (older gate_job) crashing or falsely refusing.
        self.assertIsNone(refusal({"removed": 1, "added": 1, "files": []}))
        text = refusal({"removed": 2, "added": 0, "files": [
            {"path": "tests/test_a.py", "removed": 2, "added": 0}]})
        self.assertTrue(text.startswith("The gate refused the change: it removes 2 test definitions and adds 0."))


class HiddenRefusal(unittest.TestCase):
    def test_empty_is_none(self):
        self.assertIsNone(hidden_refusal([]))

    def test_text_names_each_hidden_test(self):
        # Catches: a test pytest cannot collect passing the gate, or the refusal not naming where it is.
        text = hidden_refusal([{"path": "tests/test_x.py", "test": "test_c", "line": 12}])
        self.assertTrue(text.startswith("The gate refused the change: pytest cannot collect these tests:"))
        self.assertIn("- tests/test_x.py:L12: test_c", text)
        self.assertTrue(text.endswith("Move each to module level or into a test class, and commit."))


if __name__ == "__main__":
    unittest.main()
