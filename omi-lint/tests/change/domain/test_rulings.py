"""rulings: the paths a report's `Ruling:` lines excuse, whole and with a reason."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.rulings import comments_excused, scope_excused


class ScopeExcused(unittest.TestCase):
    def test_scope_named_whole_with_a_reason_is_excused(self):
        # Catches: a Ruling line naming the outside file with a reason not excusing it, or one after
        # `Rulings: ` missed.
        report = ("Status: DONE\nRulings: Ruling: p/b.py the import moved there\n"
                  "Ruling: `p/c.py`: its test needed a fixture\n")
        self.assertEqual(scope_excused(report, ["p/b.py", "p/c.py", "p/d.py"]), {"p/b.py", "p/c.py"})

    def test_longer_path_excuses_nothing(self):
        # Catches: `p/b.py` excused by a ruling about `x/p/b.py` or `p/b.py.bak`.
        for ruling in ("Ruling: x/p/b.py moved", "Ruling: p/b.py.bak moved", "Ruling: p/b.pyc moved"):
            with self.subTest(ruling=ruling):
                self.assertEqual(scope_excused(ruling + "\n", ["p/b.py"]), set())

    def test_path_without_a_reason_excuses_nothing(self):
        # Catches: a bare path in a Ruling line counted as a reason.
        for ruling in ("Ruling: p/b.py", "Ruling: `p/b.py`:", "Rulings: Ruling: p/b.py ."):
            with self.subTest(ruling=ruling):
                self.assertEqual(scope_excused(ruling + "\n", ["p/b.py"]), set())

    def test_comment_ruling_does_not_excuse_scope(self):
        # Catches: `Ruling: comment <path> <reason>` read as a scope ruling, "comment" as its reason.
        report = "Ruling: comment p/b.py the docstring described the old limit\n"
        self.assertEqual(scope_excused(report, ["p/b.py"]), set())
        self.assertEqual(comments_excused(report, ["p/b.py"]), {"p/b.py"})

    def test_path_outside_a_ruling_line_excuses_nothing(self):
        # Catches: any line of the report naming the path, such as a Proof line, excusing it.
        self.assertEqual(scope_excused("Proof: p/b.py:3 removed -> test_x failed\n", ["p/b.py"]), set())


class CommentsExcused(unittest.TestCase):
    def test_comment_ruling_needs_the_whole_path_and_a_reason(self):
        # Catches: a comment ruling with no reason, or for a longer path, excusing the comment.
        for ruling in ("Ruling: comment p/b.py", "Ruling: comment x/p/b.py stale", "Ruling: p/b.py stale"):
            with self.subTest(ruling=ruling):
                self.assertEqual(comments_excused(ruling + "\n", ["p/b.py"]), set())

    def test_comment_ruling_after_rulings(self):
        # Catches: the first ruling, written after `Rulings: `, missed.
        self.assertEqual(comments_excused("Rulings: Ruling: comment p/b.py stale note\n", ["p/b.py"]),
                         {"p/b.py"})
