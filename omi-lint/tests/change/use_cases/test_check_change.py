"""check_change: one violation per broken change rule, in rule order. `allow` turns rules off."""
import unittest

import helpers  # noqa: F401
from fake_change_source import FakeChangeSource
from omi_lint.change.domain.task_file import LintTask
from omi_lint.change.use_cases.check_change import check_change

SCOPE_FIX = 'undo the change, or name the path in a "Ruling:" line of the report with the reason'


def task(**over):
    base = dict(repo="r", base="develop", files=("p/a.py", "p/tests/"), auto_files=("p/docs/",),
                allow=frozenset(), excused=frozenset(),
                test_commands=(("p", "pytest tests"),), report="report.md")
    base.update(over)
    return LintTask(**base)


def rows(result):
    return [(v.rule, v.path, v.line, v.problem) for v in result.violations]


class Rules(unittest.TestCase):
    def test_scope_outside_files(self):
        # Catches: a change to a file the task never named passing.
        result = check_change(task(), FakeChangeSource(changed=["b.py"]))
        self.assertEqual(rows(result), [("scope", "b.py", None, "is outside the task's Files")])
        self.assertEqual(result.violations[0].fix, SCOPE_FIX)
        self.assertEqual(result.auto_scope, [])

    def test_auto_file_is_listed_not_a_violation(self):
        # Catches: an automatic file (tests/docs of a named plugin) refused as outside Files.
        result = check_change(task(), FakeChangeSource(changed=["p/docs/note.md"]))
        self.assertEqual(result.violations, [])
        self.assertEqual(result.auto_scope, ["p/docs/note.md"])

    def test_lost_tests(self):
        # Catches: a deleted test passing.
        diff = ("diff --git a/p/tests/test_a.py b/p/tests/test_a.py\n"
                "--- a/p/tests/test_a.py\n+++ b/p/tests/test_a.py\n@@ -1,2 +0,0 @@\n"
                "-def test_one():\n-    assert f(1) == 2\n")
        result = check_change(task(), FakeChangeSource(changed=["p/tests/test_a.py"], diff=diff))
        self.assertEqual(rows(result), [
            ("lost-tests", "p/tests/test_a.py", None, "loses 1 test definitions (-1 +0)"),
            ("lost-asserts", "p/tests/test_a.py", None, "loses 1 assertion lines (-1 +0)")])

    def test_lost_comments(self):
        # Catches: a deleted comment passing.
        diff = ("diff --git a/p/a.py b/p/a.py\n"
                "--- a/p/a.py\n+++ b/p/a.py\n@@ -1,1 +1,0 @@\n"
                "-# a note\n")
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"], diff=diff))
        self.assertEqual(rows(result),
                         [("lost-comments", "p/a.py", None, "loses 1 comment or docstring lines (-1 +0)")])

    def test_lost_shortcuts(self):
        # Catches: a deleted `shortcut:` marker passing as an ordinary comment.
        diff = ("diff --git a/p/a.py b/p/a.py\n"
                "--- a/p/a.py\n+++ b/p/a.py\n@@ -1,1 +1,0 @@\n"
                "-# shortcut: paginate\n")
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"], diff=diff))
        self.assertEqual(rows(result), [
            ("lost-comments", "p/a.py", None, "loses 1 comment or docstring lines (-1 +0)"),
            ("lost-shortcuts", "p/a.py", None, "loses 1 shortcut: markers (-1 +0)")])

    def test_duplicate_test(self):
        # Catches: a copied test body passing.
        base = "def test_one():\n    assert f(1) == 2\n"
        head = base + "\ndef test_two():\n    assert f(1) == 2\n"
        result = check_change(task(), FakeChangeSource(changed=["p/tests/test_a.py"],
                                                        base_texts={"p/tests/test_a.py": base},
                                                        head_texts={"p/tests/test_a.py": head}))
        self.assertEqual(rows(result),
                         [("duplicate-test", "p/tests/test_a.py", None, "test_two duplicates test_one")])
        self.assertEqual(result.violations[0].fix, "remove or change it")

    def test_hidden_test(self):
        # Catches: a test nested in a function (pytest cannot collect it) passing.
        base = "def test_one():\n    pass\n"
        head = base + "\ndef helper():\n    def test_hidden():\n        pass\n"
        result = check_change(task(), FakeChangeSource(changed=["p/tests/test_a.py"],
                                                        base_texts={"p/tests/test_a.py": base},
                                                        head_texts={"p/tests/test_a.py": head}))
        self.assertEqual(rows(result),
                         [("hidden-test", "p/tests/test_a.py", 5, "pytest cannot collect test_hidden")])
        self.assertEqual(result.violations[0].fix, "move it to module level or into a test class")

    def test_uncollected_test(self):
        # Catches: an added test file no verify command runs passing.
        result = check_change(task(test_commands=(("p", "pytest p/other"),)),
                              FakeChangeSource(changed=["p/tests/test_new.py"],
                                               added=["p/tests/test_new.py"]))
        self.assertEqual(rows(result),
                         [("uncollected-test", "p/tests/test_new.py", None, "is run by no verify command")])
        self.assertEqual(result.violations[0].fix,
                         "main adds it to a verify command in .omi/omi-setting.json")

    def test_rule_order_scope_duplicate_uncollected(self):
        # Catches: violations out of the rule order of the Global Constraints.
        base = "def test_one():\n    assert f(1) == 2\n"
        head = base + "\ndef test_two():\n    assert f(1) == 2\n"
        t = task(test_commands=(("p", "pytest p/other"),))
        result = check_change(t, FakeChangeSource(
            changed=["p/tests/test_new.py", "q/b.py"], added=["p/tests/test_new.py"],
            base_texts={"p/tests/test_new.py": ""}, head_texts={"p/tests/test_new.py": head}))
        self.assertEqual([r for r, _, _, _ in rows(result)],
                         ["scope", "duplicate-test", "uncollected-test"])

    def test_lost_tests_before_lost_asserts_across_files(self):
        # Catches: lost_tests sorting by path only, so an assert loss in a.py prints before a
        # test loss in b.py though `lost-tests` precedes `lost-asserts` in the rule order.
        diff = ("diff --git a/p/tests/test_a.py b/p/tests/test_a.py\n"
                "--- a/p/tests/test_a.py\n+++ b/p/tests/test_a.py\n@@ -1,2 +1,1 @@\n"
                " def test_one():\n"
                "-    assert f(1) == 2\n"
                "diff --git a/p/tests/test_b.py b/p/tests/test_b.py\n"
                "--- a/p/tests/test_b.py\n+++ b/p/tests/test_b.py\n@@ -1,1 +0,0 @@\n"
                "-def test_two():\n")
        result = check_change(task(), FakeChangeSource(
            changed=["p/tests/test_a.py", "p/tests/test_b.py"], diff=diff))
        self.assertEqual([r for r, _, _, _ in rows(result)], ["lost-tests", "lost-asserts"])
        self.assertEqual([p for _, p, _, _ in rows(result)],
                         ["p/tests/test_b.py", "p/tests/test_a.py"])

    def test_lost_comments_before_lost_shortcuts_across_files(self):
        # Catches: lost_comments sorting by path only, so a shortcut loss in a.py prints before
        # a comment loss in b.py though `lost-comments` precedes `lost-shortcuts`.
        diff = ("diff --git a/a.py b/a.py\n"
                "--- a/a.py\n+++ b/a.py\n@@ -1,3 +1,2 @@\n"
                " x = 1\n"
                " # keep this note\n"
                "-# shortcut: paginate\n"
                "diff --git a/b.py b/b.py\n"
                "--- a/b.py\n+++ b/b.py\n@@ -1,1 +0,0 @@\n"
                "-# a note\n")
        result = check_change(task(files=("a.py", "b.py")), FakeChangeSource(
            changed=["a.py", "b.py"], diff=diff))
        self.assertEqual([r for r, _, _, _ in rows(result)],
                         ["lost-comments", "lost-comments", "lost-shortcuts"])
        self.assertEqual([p for _, p, _, _ in rows(result)], ["a.py", "b.py", "a.py"])


class Allow(unittest.TestCase):
    def test_allow_tests_turns_off_lost_and_duplicate(self):
        # Catches: `allow: tests` not silencing the test rules.
        diff = ("diff --git a/p/tests/test_a.py b/p/tests/test_a.py\n"
                "--- a/p/tests/test_a.py\n+++ b/p/tests/test_a.py\n@@ -1,2 +0,0 @@\n"
                "-def test_one():\n-    assert f(1) == 2\n")
        result = check_change(task(allow=frozenset({"tests"})),
                              FakeChangeSource(changed=["p/tests/test_a.py"], diff=diff))
        self.assertEqual(result.violations, [])
        base = "def test_one():\n    assert f(1) == 2\n"
        head = base + "\ndef test_two():\n    assert f(1) == 2\n"
        result = check_change(task(allow=frozenset({"tests"})),
                              FakeChangeSource(changed=["p/tests/test_a.py"],
                                                base_texts={"p/tests/test_a.py": base},
                                                head_texts={"p/tests/test_a.py": head}))
        self.assertEqual(result.violations, [])

    def test_allow_comments_turns_off_lost_comments_and_shortcuts(self):
        # Catches: `allow: comments` not silencing the comment rules.
        diff = ("diff --git a/p/a.py b/p/a.py\n"
                "--- a/p/a.py\n+++ b/p/a.py\n@@ -1,1 +1,0 @@\n"
                "-# shortcut: paginate\n")
        result = check_change(task(allow=frozenset({"comments"})),
                              FakeChangeSource(changed=["p/a.py"], diff=diff))
        self.assertEqual(result.violations, [])

    def test_hidden_test_is_never_allowed(self):
        # Catches: allow tests/comments silencing a hidden test, which pytest would never run.
        base = "def test_one():\n    pass\n"
        head = base + "\ndef helper():\n    def test_hidden():\n        pass\n"
        result = check_change(task(allow=frozenset({"tests", "comments"})),
                              FakeChangeSource(changed=["p/tests/test_a.py"],
                                                base_texts={"p/tests/test_a.py": base},
                                                head_texts={"p/tests/test_a.py": head}))
        self.assertEqual([r for r, _, _, _ in rows(result)], ["hidden-test"])


if __name__ == "__main__":
    unittest.main()
