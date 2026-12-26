"""loss_rules: one violation per file for a net loss of tests, assertions, comments or `shortcut:` markers."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.loss_rules import lost_comments, lost_tests

RESTORE = "restore them at their new place, or ask main to allow it in the plan"
PUT_BACK = "put each back word for word at its new place, or ask main to allow it in the plan"


def row(path, removed, added, asserts_removed=0, asserts_added=0):
    return {"path": path, "removed": removed, "added": added,
            "asserts_removed": asserts_removed, "asserts_added": asserts_added}


def found(violations):
    return [(v.rule, v.path, v.problem) for v in violations]


def comments(files):
    """The counts of count_comments for {path: (removed, added, shortcuts removed, shortcuts added)}."""
    keys = ("comments_removed", "comments_added", "shortcuts_removed", "shortcuts_added")
    rows = {path: dict(zip(keys, values)) for path, values in files.items()}
    return {**{k: sum(r[k] for r in rows.values()) for k in keys}, "files": rows}


class LostTests(unittest.TestCase):
    def test_lost_tests_names_each_losing_file(self):
        rows = [row("t/test_a.py", 5, 2), row("t/test_b.py", 0, 1)]
        self.assertEqual(found(lost_tests(rows, frozenset())),
                         [("lost-tests", "t/test_a.py", "loses 3 test definitions (-5 +2)")])

    def test_net_loss(self):
        # Catches: a change that deleted test files (the OMI-330 shape) passing.
        got = lost_tests([row("omi-board/tests/test_relations.py", 4, 0),
                          row("omi-board/tests/test_items.py", 44, 0)], frozenset())
        self.assertEqual(found(got), [
            ("lost-tests", "omi-board/tests/test_items.py", "loses 44 test definitions (-44 +0)"),
            ("lost-tests", "omi-board/tests/test_relations.py", "loses 4 test definitions (-4 +0)")])
        self.assertEqual([(v.line, v.fix) for v in got], [(None, RESTORE)] * 2)

    def test_no_net_loss_is_empty(self):
        # Catches: a moved test (equal removed and added) refused as if tests had been dropped.
        self.assertEqual(lost_tests([row("tests/test_a.py", 2, 0), row("tests/e2e/test_a.py", 0, 2)],
                                    frozenset()), [])

    def test_assertion_loss(self):
        # Catches: an assertion dropped while moving a test (definition count held) passing (OMI-334).
        got = lost_tests([row("tests/test_a.py", 1, 1, 3, 1), row("tests/test_b.py", 0, 0, 0, 2)],
                         frozenset())
        self.assertEqual(found(got), [])
        got = lost_tests([row("tests/test_a.py", 1, 1, 3, 1), row("tests/test_b.py", 0, 0, 0, 0)],
                         frozenset())
        self.assertEqual(found(got), [("lost-asserts", "tests/test_a.py", "loses 2 assertion lines (-3 +1)")])
        self.assertEqual(got[0].fix, RESTORE)

    def test_tests_and_assertions_of_one_file(self):
        self.assertEqual(found(lost_tests([row("tests/test_a.py", 2, 1, 3, 1)], frozenset())), [
            ("lost-tests", "tests/test_a.py", "loses 1 test definitions (-2 +1)"),
            ("lost-asserts", "tests/test_a.py", "loses 2 assertion lines (-3 +1)")])

    def test_equal_assertions_is_empty(self):
        # Catches: a one-for-one assertion rewrite or a moved test with its assertions refused.
        self.assertEqual(lost_tests([row("tests/test_a.py", 2, 0, 3, 0), row("tests/test_b.py", 0, 2, 0, 3)],
                                    frozenset()), [])

    def test_assert_loss_only_in_excused_file_is_empty(self):
        # Catches: a task told to fix a finding by deleting an assertion refused (OMI-532).
        self.assertEqual(lost_tests([row("tests/test_a.py", 1, 1, 3, 1)], frozenset({"tests/test_a.py"})), [])

    def test_excused_loss_comes_off_the_total(self):
        # Catches: another file's move counted as a loss because the excused file's loss stayed in the total.
        rows = [row("tests/test_a.py", 1, 1, 3, 1), row("tests/test_b.py", 0, 0, 1, 0),
                row("tests/test_c.py", 0, 0, 0, 1)]
        self.assertEqual(lost_tests(rows, frozenset({"tests/test_a.py"})), [])

    def test_assert_loss_in_other_file_still_refuses(self):
        # Catches: the excused file's loss excusing an assertion loss elsewhere, or the file still listed.
        got = lost_tests([row("tests/test_a.py", 1, 1, 3, 1), row("tests/test_b.py", 1, 1, 2, 0)],
                         frozenset({"tests/test_a.py"}))
        self.assertEqual(found(got), [("lost-asserts", "tests/test_b.py", "loses 2 assertion lines (-2 +0)")])

    def test_assert_moved_into_excused_file_is_empty(self):
        # Catches: an assertion moved from a file without a finding into one with a finding counted as lost.
        self.assertEqual(lost_tests([row("tests/test_a.py", 1, 0, 2, 0), row("tests/test_b.py", 1, 2, 0, 2)],
                                    frozenset({"tests/test_b.py"})), [])

    def test_test_def_loss_in_excused_file_still_refuses(self):
        # Catches: a finding excusing the deletion of a test definition.
        self.assertEqual(found(lost_tests([row("tests/test_a.py", 2, 1)], frozenset({"tests/test_a.py"}))),
                         [("lost-tests", "tests/test_a.py", "loses 1 test definitions (-2 +1)")])

    def test_assert_net_gain_in_excused_still_counts_for_others(self):
        # Catches: a net gain in an excused file no longer counting for an assertion loss in another file.
        self.assertEqual(lost_tests([row("tests/test_a.py", 1, 1, 2, 5), row("tests/test_b.py", 1, 1, 2, 0)],
                                    frozenset({"tests/test_a.py"})), [])

    def test_rows_without_assert_keys(self):
        self.assertEqual(lost_tests([{"path": "tests/test_a.py", "removed": 1, "added": 1}], frozenset()), [])
        self.assertEqual(found(lost_tests([{"path": "tests/test_a.py", "removed": 2, "added": 0}], frozenset())),
                         [("lost-tests", "tests/test_a.py", "loses 2 test definitions (-2 +0)")])


class LostComments(unittest.TestCase):
    def test_names_files_losing_comments(self):
        got = lost_comments(comments({"a.py": (3, 0, 0, 0), "b.py": (0, 1, 0, 0)}), frozenset())
        self.assertEqual(found(got), [("lost-comments", "a.py", "loses 3 comment or docstring lines (-3 +0)")])
        self.assertEqual((got[0].line, got[0].fix), (None, PUT_BACK))

    def test_shortcut_loss_is_named(self):
        got = lost_comments(comments({"a.py": (1, 1, 3, 2)}), frozenset())
        self.assertEqual(found(got), [("lost-shortcuts", "a.py", "loses 1 shortcut: markers (-3 +2)")])
        self.assertEqual(got[0].fix, PUT_BACK)

    def test_no_loss_is_empty(self):
        self.assertEqual(lost_comments(comments({"a.py": (2, 2, 1, 1)}), frozenset()), [])
        self.assertEqual(lost_comments({}, frozenset()), [])

    def test_shortcut_moved_to_another_file_is_empty(self):
        self.assertEqual(lost_comments(comments({"a.py": (1, 0, 1, 0), "b.py": (0, 1, 0, 1)}), frozenset()), [])

    def test_loss_only_in_excused_file_is_empty(self):
        # Catches: a task told to fix a finding by deleting a comment refused (OMI-532).
        self.assertEqual(lost_comments(comments({"a.py": (3, 1, 0, 0)}), frozenset({"a.py"})), [])

    def test_loss_in_other_file_still_refuses(self):
        # Catches: the excused file's loss excusing a loss elsewhere, or the file still listed.
        got = lost_comments(comments({"b.py": (2, 0, 0, 0), "a.py": (3, 1, 0, 0)}), frozenset({"a.py"}))
        self.assertEqual(found(got), [("lost-comments", "b.py", "loses 2 comment or docstring lines (-2 +0)")])

    def test_moved_into_excused_file_is_empty(self):
        # Catches: a comment moved from a file without a finding into one with a finding counted as lost.
        self.assertEqual(lost_comments(comments({"a.py": (2, 0, 0, 0), "b.py": (0, 2, 0, 0)}),
                                       frozenset({"b.py"})), [])

    def test_shortcut_loss_in_excused_file_still_refuses(self):
        # Catches: a finding excusing the removal of a `shortcut:` marker.
        got = lost_comments(comments({"a.py": (1, 0, 1, 0)}), frozenset({"a.py"}))
        self.assertEqual(found(got), [("lost-shortcuts", "a.py", "loses 1 shortcut: markers (-1 +0)")])

    def test_net_gain_in_excused_file_still_counts_for_others(self):
        # Catches: a net gain in an excused file no longer counting for a loss in another file.
        self.assertEqual(lost_comments(comments({"a.py": (2, 5, 0, 0), "b.py": (2, 0, 0, 0)}),
                                       frozenset({"a.py"})), [])
