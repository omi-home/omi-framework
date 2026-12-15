"""The task-body marker that allows dropping tests, and the gate's refusal text for a net test loss."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.test_drop import allows_drop, refusal


class AllowsDrop(unittest.TestCase):
    def test_marker_with_reason_allows(self):
        # Catches: an explicit "may drop (reason)" in the task body not exempting the gate's test-drop check.
        self.assertTrue(allows_drop("**Tests:** may drop (feature removed)"))

    def test_marker_without_reason_does_not_allow(self):
        # Catches: a bare may-drop line with no reason waiving the gate's test-drop check.
        self.assertFalse(allows_drop("**Tests:** may drop"))

    def test_empty_body_does_not_allow(self):
        self.assertFalse(allows_drop(""))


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


if __name__ == "__main__":
    unittest.main()
