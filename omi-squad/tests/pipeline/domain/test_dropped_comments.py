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

    def test_loss_only_in_excused_file_is_none(self):
        # Catches: a task told to fix a finding by deleting a comment refused by the gate (OMI-532).
        counts = {"comments_removed": 3, "comments_added": 1, "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 3, "comments_added": 1}}}
        self.assertIsNone(refusal(counts, frozenset({"a.py"})))

    def test_loss_in_other_file_still_refuses_with_less_removed(self):
        # Catches: the excused file's loss excusing a loss elsewhere, or the file still listed/refused total.
        counts = {"comments_removed": 5, "comments_added": 1, "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 3, "comments_added": 1},
                                    "b.py": {"comments_removed": 2, "comments_added": 0}}}
        text = refusal(counts, frozenset({"a.py"}))
        self.assertTrue(text.startswith(
            "The gate refused the change: it removes 3 comment or docstring lines and adds 1."), text)
        self.assertIn("- b.py: -2 +0", text)
        self.assertNotIn("- a.py:", text)

    def test_moved_into_excused_file_is_none(self):
        # Catches: a comment moved from a file without a finding into one with a finding counted as lost.
        counts = {"comments_removed": 2, "comments_added": 2, "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 2, "comments_added": 0},
                                    "b.py": {"comments_removed": 0, "comments_added": 2}}}
        self.assertIsNone(refusal(counts, frozenset({"b.py"})))

    def test_shortcut_loss_in_excused_file_still_refuses(self):
        # Catches: a finding excusing the removal of a `shortcut:` marker (the file has a net comment loss,
        # so its excused loss is positive and a mutation excusing shortcuts by it would hide the marker).
        counts = {"comments_removed": 1, "comments_added": 0, "shortcuts_removed": 1, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 1, "comments_added": 0,
                                             "shortcuts_removed": 1, "shortcuts_added": 0}}}
        text = refusal(counts, frozenset({"a.py"}))
        self.assertTrue(text.startswith("The gate refused the change:"), text)
        self.assertIn("It removes 1 shortcut: marker and adds 0.", text)
        self.assertNotIn("comment or docstring lines", text)

    def test_net_gain_in_excused_file_does_not_offset(self):
        # Catches: a net gain in an excused file hiding a real loss in another file: the gain still counts in
        # the added total, but the excused loss is floored at added, so the other file's loss is named only
        # when the total still exceeds -- here the total is a net gain, so nothing refuses (spec: gain counts).
        counts = {"comments_removed": 4, "comments_added": 5, "shortcuts_removed": 0, "shortcuts_added": 0,
                  "comment_files": {"a.py": {"comments_removed": 2, "comments_added": 5},
                                    "b.py": {"comments_removed": 2, "comments_added": 0}}}
        self.assertIsNone(refusal(counts, frozenset({"a.py"})))
