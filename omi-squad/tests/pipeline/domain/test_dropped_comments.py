"""dropped_comments: the plan marker and the gate text for a net loss of comments."""
import unittest

from omi_squad.pipeline.domain.dropped_comments import allows_drop, refusal


class DroppedComments(unittest.TestCase):
    def test_refusal_names_files_losing_comments(self):
        counts = {"comments_removed": 3, "comments_added": 1, "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 3, "comments_added": 0},
                                    "b.py": {"comments_removed": 0, "comments_added": 1}}}
        text = refusal(counts)
        self.assertTrue(text.startswith(
            "The gate refused the change: it removes 3 comment or docstring lines and adds 1."), text)
        self.assertIn("- a.py: -3 +0", text)
        self.assertNotIn("b.py", text)
        self.assertTrue(text.endswith("Put each comment back word for word at its new place, "
                                      "or ask main to allow it in the plan."))

    def test_shortcut_loss_is_named(self):
        counts = {"comments_removed": 1, "comments_added": 1, "shortcuts_removed": 3, "shortcuts_added": 2}
        text = refusal(counts)
        self.assertTrue(text.startswith("The gate refused the change:"))
        self.assertIn("It removes 3 shortcut: markers and adds 2.", text)
        one = refusal({"comments_removed": 0, "comments_added": 0, "shortcuts_removed": 1, "shortcuts_added": 0})
        self.assertIn("It removes 1 shortcut: marker and adds 0.", one)

    def test_no_loss_is_none(self):
        counts = {"comments_removed": 2, "comments_added": 2, "shortcuts_removed": 1, "shortcuts_added": 1}
        self.assertIsNone(refusal(counts))
        self.assertIsNone(refusal({}))

    def test_marker(self):
        self.assertTrue(allows_drop("**Comments:** may drop (dead code removed)"))
        self.assertFalse(allows_drop("**Comments:** may drop (<reason>)"))
        self.assertFalse(allows_drop(None))
