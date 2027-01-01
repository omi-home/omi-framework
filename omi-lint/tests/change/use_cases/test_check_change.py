"""check_change: one violation per broken change rule, in rule order. `allow` turns rules off."""
import unittest

import helpers  # noqa: F401
from fake_change_source import FakeChangeSource
from omi_lint.change.domain.task_file import LintTask
from omi_lint.change.use_cases.check_change import check_change

UNTOUCHED = "names {}, which this change does not touch; paths are relative to the repo root"
SCOPE_FIX = 'undo the change, or name the path in a "Ruling:" line of the report with the reason'


def task(**over):
    base = dict(repo="r", base="develop", files=("p/a.py", "p/tests/"), auto_files=("p/docs/",),
                allow=frozenset(), excused=frozenset(),
                test_commands=(("p", "pytest tests"),), report="report.md")
    base.update(over)
    return LintTask(**base)


COMMENT_DIFF = ("diff --git a/p/a.py b/p/a.py\n"
                "--- a/p/a.py\n+++ b/p/a.py\n@@ -1,1 +1,0 @@\n"
                "-# a note\n")


def rows(result):
    return [(v.rule, v.path, v.line, v.problem) for v in result.violations]


class Rules(unittest.TestCase):
    def test_scope_outside_files(self):
        # Catches: a change to a file the task never named passing.
        result = check_change(task(), FakeChangeSource(changed=["b.py"]))
        self.assertEqual(rows(result), [("scope", "b.py", None, "is outside the task's Files")])
        self.assertEqual(result.violations[0].fix, SCOPE_FIX)
        self.assertEqual(result.auto_scope, [])

    def test_excused_scope_is_in_both_lists(self):
        # Catches: a Ruling line dropping the scope violation, so the gate no longer stops for main, or not
        # marking it, so omi-lint still exits 1.
        result = check_change(task(), FakeChangeSource(changed=["b.py", "c.py"]),
                              report="Rulings: Ruling: b.py the shared helper moved there\n")
        self.assertEqual([v.path for v in result.violations], ["b.py", "c.py"])
        self.assertEqual([v.path for v in result.ruled], ["b.py"])

    def test_no_report_excuses_nothing(self):
        # Catches: the check of `omi-check.py`, which has no report, marking anything ruled.
        self.assertEqual(check_change(task(), FakeChangeSource(changed=["b.py"])).ruled, [])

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

    def test_excused_comment_is_only_ruled(self):
        # Catches: a comment the change made wrong, removed with a Ruling line, still refusing the change.
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"], diff=COMMENT_DIFF),
                              report="Ruling: comment p/a.py it described the old limit\n")
        self.assertEqual(result.violations, [])
        self.assertEqual([(v.rule, v.path) for v in result.ruled], [("lost-comments", "p/a.py")])

    def test_excused_comment_leaves_the_change_wide_total(self):
        # Catches: an excused file's lost comment still counted against the others, so a comment that only
        # moved from b.py to c.py is refused as lost.
        diff = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1,1 +1,0 @@\n-# stale note\n"
                "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1,1 +1,0 @@\n-# moved note\n"
                "diff --git a/c.py b/c.py\n--- a/c.py\n+++ b/c.py\n@@ -0,0 +1,1 @@\n+# moved note\n")
        result = check_change(task(files=("a.py", "b.py", "c.py")),
                              FakeChangeSource(changed=["a.py", "b.py", "c.py"], diff=diff),
                              report="Ruling: comment a.py it named the old limit\n")
        self.assertEqual(result.violations, [])
        self.assertEqual([(v.rule, v.path) for v in result.ruled], [("lost-comments", "a.py")])

    def test_scope_ruling_does_not_excuse_a_comment(self):
        # Catches: a plain Ruling naming the file excusing its lost comments too.
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"], diff=COMMENT_DIFF),
                              report="Ruling: p/a.py it described the old limit\n")
        self.assertEqual([v.rule for v in result.violations], ["lost-comments"])
        self.assertEqual(result.ruled, [])

    def test_shortcut_marker_is_never_excused(self):
        # Catches: a comment ruling excusing a removed `shortcut:` marker with the comment.
        diff = ("diff --git a/p/a.py b/p/a.py\n"
                "--- a/p/a.py\n+++ b/p/a.py\n@@ -1,1 +1,0 @@\n"
                "-# shortcut: paginate\n")
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"], diff=diff),
                              report="Ruling: comment p/a.py pagination is done\n")
        self.assertEqual(rows(result), [("lost-shortcuts", "p/a.py", None, "loses 1 shortcut: markers (-1 +0)")])
        self.assertEqual([v.rule for v in result.ruled], ["lost-comments"])

    def test_lost_tests_are_never_excused(self):
        # Catches: a Ruling naming a test file excusing its lost tests and assertions.
        diff = ("diff --git a/p/tests/test_a.py b/p/tests/test_a.py\n"
                "--- a/p/tests/test_a.py\n+++ b/p/tests/test_a.py\n@@ -1,2 +0,0 @@\n"
                "-def test_one():\n-    assert f(1) == 2\n")
        result = check_change(task(), FakeChangeSource(changed=["p/tests/test_a.py"], diff=diff),
                              report="Ruling: comment p/tests/test_a.py gone\nRuling: p/tests/test_a.py gone\n")
        self.assertEqual([v.rule for v in result.violations], ["lost-tests", "lost-asserts"])
        self.assertEqual(result.ruled, [])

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

    def test_proof_malformed(self):
        # Catches: a Proof line without file:line -> test failed passing.
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"]), report="Proof: none\n")
        self.assertEqual(rows(result), [
            ("proof", "report.md", 1, 'is not "Proof: <file>:<line> <change> -> <test> failed"')])
        self.assertEqual(result.violations[0].fix,
                         "correct the line; prove it again when the code changed")

    def test_proof_names_unchanged_file(self):
        # Catches: a Proof line naming a file the branch never touched passing.
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"]),
                              report="Proof: other/b.py:3 changed -> test_one failed\n")
        self.assertEqual(rows(result), [
            ("proof", "report.md", 1, UNTOUCHED.format("other/b.py"))])

    def test_proof_names_untouched_file_when_a_test_changed(self):
        # Catches: a task that adds only tests refused for naming the production file it broke and restored.
        result = check_change(task(), FakeChangeSource(
            changed=["p/tests/test_a.py"], head_texts={"p/b.py": "1\n2\n3\n"}, tests={"test_one"}),
            report="Proof: p/b.py:3 removed the guard -> test_one failed\n")
        self.assertEqual(result.violations, [])

    def test_proof_untouched_file_without_a_changed_test_is_refused(self):
        # Catches: any file at HEAD accepted when the change touches no test, so no proof ran a new test.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "x\n", "p/b.py": "1\n"}, tests={"test_one"}),
            report="Proof: p/b.py:1 removed -> test_one failed\n")
        self.assertEqual(rows(result), [("proof", "report.md", 1, UNTOUCHED.format("p/b.py"))])

    def test_proof_untouched_missing_file_is_refused(self):
        # Catches: a file that is not at HEAD accepted because a test changed.
        result = check_change(task(), FakeChangeSource(changed=["p/tests/test_a.py"], tests={"test_one"}),
                              report="Proof: p/ghost.py:1 removed -> test_one failed\n")
        self.assertEqual(rows(result), [("proof", "report.md", 1, UNTOUCHED.format("p/ghost.py"))])

    def test_proof_untouched_file_line_past_its_end(self):
        # Catches: the line of an untouched file never checked.
        result = check_change(task(), FakeChangeSource(
            changed=["p/tests/test_a.py"], head_texts={"p/b.py": "1\n"}, tests={"test_one"}),
            report="Proof: p/b.py:4 removed -> test_one failed\n")
        self.assertEqual(rows(result), [("proof", "report.md", 1, "names line 4 of p/b.py, which has 1 lines")])

    def test_proof_path_may_start_with_the_repo(self):
        # Catches: `<repo>/p/a.py` or `<last folder of repo>/p/a.py` refused for the changed `p/a.py`.
        for repo, path in (("r", "r/p/a.py"), ("ws/r", "ws/r/p/a.py"), ("ws/r", "r/p/a.py")):
            with self.subTest(path=path):
                result = check_change(task(repo=repo), FakeChangeSource(
                    changed=["p/a.py"], head_texts={"p/a.py": "x\n"}, tests={"test_one"}),
                    report=f"Proof: {path}:1 changed -> test_one failed\n")
                self.assertEqual(result.violations, [])

    def test_proof_each_named_line_must_exist(self):
        # Catches: only the first line of `a.py:1,5` or of a range checked.
        for lines in ("1,5", "1-5"):
            with self.subTest(lines=lines):
                result = check_change(task(), FakeChangeSource(
                    changed=["p/a.py"], head_texts={"p/a.py": "x\ny\n"}, tests={"test_one"}),
                    report=f"Proof: p/a.py:{lines} changed -> test_one failed\n")
                self.assertEqual(rows(result), [("proof", "report.md", 1, "names line 5 of p/a.py, which has 2 lines")])

    def test_proof_names_file_by_suffix_is_accepted(self):
        # Catches: a Proof line naming `b.py` for changed `p/b.py` refused.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "x\n"},
            tests={"test_one"}),
            report="Proof: a.py:1 changed -> test_one failed\n")
        self.assertEqual(result.violations, [])

    def test_proof_line_past_end_of_file(self):
        # Catches: a Proof line naming line 99 of a two-line file passing.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "x\ny\n"},
            tests={"test_one"}),
            report="Proof: p/a.py:99 changed -> test_one failed\n")
        self.assertEqual(rows(result), [
            ("proof", "report.md", 1, "names line 99 of p/a.py, which has 2 lines")])

    def test_proof_suffix_matching_two_files_is_accepted_when_any_has_the_line(self):
        # Catches: a bare suffix (`a.py`) matching x/a.py and y/a.py being judged by the
        # first one alone, so line 5 of the 9-line file refused for the 2-line file.
        result = check_change(task(files=("x/a.py", "y/a.py")), FakeChangeSource(
            changed=["x/a.py", "y/a.py"],
            head_texts={"x/a.py": "1\n2\n", "y/a.py": "1\n2\n3\n4\n5\n6\n7\n8\n9\n"},
            tests={"test_one"}),
            report="Proof: a.py:5 changed -> test_one failed\n")
        self.assertEqual(result.violations, [])

    def test_proof_suffix_matching_two_files_names_the_first_when_none_has_the_line(self):
        # Catches: a suffix proof past every matching file's end passing, or naming the
        # wrong file (not the first match) in the violation.
        result = check_change(task(files=("x/a.py", "y/a.py")), FakeChangeSource(
            changed=["x/a.py", "y/a.py"],
            head_texts={"x/a.py": "1\n2\n", "y/a.py": "1\n2\n3\n"},
            tests={"test_one"}),
            report="Proof: a.py:9 changed -> test_one failed\n")
        self.assertEqual(rows(result), [
            ("proof", "report.md", 1, "names line 9 of a.py, which has 2 lines")])

    def test_proof_names_missing_test(self):
        # Catches: a Proof line naming a test that does not exist passing.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "x\n"}),
            report="Proof: p/a.py:1 changed -> test_ghost failed\n")
        self.assertEqual(rows(result), [
            ("proof", "report.md", 1, "names the test test_ghost, which does not exist")])

    def test_moved_line_inside_the_file_is_accepted(self):
        # Catches: a proof whose line moved after a later fix being refused.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "a\nb\nc\n"},
            tests={"test_one"}),
            report="Proof: p/a.py:3 changed -> test_one failed\n")
        self.assertEqual(result.violations, [])

    def test_free_text_test_name_is_accepted(self):
        # Catches: free-text test names (vitest/node:test) called missing.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": "x\n"}),
            report="Proof: p/a.py:1 changed -> CI cài đúng bản đã ghim failed\n")
        self.assertEqual(result.violations, [])

    def test_deleted_file_has_no_line_check(self):
        # Catches: a proof for a deleted file refused for its line.
        result = check_change(task(), FakeChangeSource(
            changed=["p/a.py"], head_texts={"p/a.py": ""},
            tests={"test_one"}),
            report="Proof: p/a.py:99 changed -> test_one failed\n")
        self.assertEqual(result.violations, [])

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

    def test_allow_proof_turns_it_off(self):
        # Catches: `allow: proof` not silencing the proof rule.
        result = check_change(task(allow=frozenset({"proof"})),
                              FakeChangeSource(changed=["p/a.py"]), report="Proof: none\n")
        self.assertEqual(result.violations, [])

    def test_no_report_is_no_violation(self):
        # Catches: a missing report file being judged instead of turning proof off.
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"]))
        self.assertEqual(result.violations, [])
        result = check_change(task(), FakeChangeSource(changed=["p/a.py"]), report=None)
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


GUARD = ("# note\n"
         "def f(x):\n"
         "    if x < 0:\n"
         "        raise ValueError(x)\n"
         "    return x\n")
UNPROVEN_FIX = "prove it, or say in the report why it needs no proof"


def added_diff(path, first, count):
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1,0 +{first},{count} @@\n" + "+x\n" * count)


def unproven_rows(result):
    return [(v.rule, v.path, v.line, v.problem) for v in result.unproven]


class UnprovenBranches(unittest.TestCase):
    def test_new_refusal_branch_with_proof_on_another_line(self):
        # Catches: a new guard added with a proof for other lines going unnamed.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 1, 6), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1 changed -> test_one failed\n")
        self.assertEqual(rows(result), [])
        self.assertEqual(unproven_rows(result),
                         [("unproven-branch", "p/a.py", 3, "new refusal branch has no Proof line")])
        self.assertEqual(result.unproven[0].fix, UNPROVEN_FIX)

    def test_proof_on_the_raise_line_covers_the_branch(self):
        # Catches: a proof naming only the raise line not counting for the branch.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 1, 6), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:4 changed -> test_one failed\n")
        self.assertEqual(result.unproven, [])

    def test_proof_range_around_the_branch_covers_it(self):
        # Catches: a range proof around a branch not covering it.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 1, 6), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1-20 changed -> test_one failed\n")
        self.assertEqual(result.unproven, [])

    def test_added_elif_reports_only_the_elif(self):
        # Catches: the old `if` above an added `elif` being named, or the `elif` missed.
        text = ("# note\n"
                "def f(x):\n"
                "    if x > 0:\n"
                "        y = 1\n"
                "    elif x == 0:\n"
                "        return None\n"
                "    return x\n")
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": text},
                                  diff=added_diff("p/a.py", 5, 2), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1 changed -> test_one failed\n")
        self.assertEqual(unproven_rows(result),
                         [("unproven-branch", "p/a.py", 5, "new refusal branch has no Proof line")])

    def test_if_whose_body_ends_in_assignment_is_no_branch(self):
        # Catches: any added `if` being called a refusal branch.
        text = ("# note\n"
                "def f(x):\n"
                "    if x < 0:\n"
                "        y = 1\n"
                "    return x\n")
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": text},
                                  diff=added_diff("p/a.py", 3, 2), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1 changed -> test_one failed\n")
        self.assertEqual(result.unproven, [])

    def test_added_except_is_an_error_branch(self):
        # Catches: an `except` handler with a `pass` body going unnamed.
        text = ("# note\n"
                "def f():\n"
                "    try:\n"
                "        g()\n"
                "    except OSError:\n"
                "        pass\n")
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": text},
                                  diff=added_diff("p/a.py", 5, 2), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1 changed -> test_one failed\n")
        self.assertEqual(unproven_rows(result),
                         [("unproven-branch", "p/a.py", 5, "new error branch has no Proof line")])

    def test_changed_body_line_below_an_old_if(self):
        # Catches: a body edit under an old `if` naming that branch again.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 4, 1), tests={"test_one"})
        result = check_change(task(), source, "Proof: p/a.py:1 changed -> test_one failed\n")
        self.assertEqual(result.unproven, [])

    def test_test_ts_and_deleted_files_report_nothing(self):
        # Catches: test files, other languages or deleted files being named as unproven branches.
        report = "Proof: none (no proof needed)\n"
        cases = [
            ("p/tests/test_a.py", GUARD, added_diff("p/tests/test_a.py", 1, 6)),
            ("p/a.ts", GUARD, added_diff("p/a.ts", 1, 6)),
            ("p/a.py", "", added_diff("p/a.py", 1, 6)),
        ]
        for path, head, diff in cases:
            with self.subTest(path=path):
                source = FakeChangeSource(changed=[path], head_texts={path: head}, diff=diff)
                result = check_change(task(), source, report)
                self.assertEqual(result.unproven, [])

    def test_unparsable_file_does_not_hide_other_files(self):
        # Catches: one file ast cannot parse stopping the other changed files from being read.
        source = FakeChangeSource(changed=["p/a.py", "p/b.py"],
                                  head_texts={"p/a.py": GUARD, "p/b.py": "def g(:\n"},
                                  diff=added_diff("p/a.py", 1, 6) + added_diff("p/b.py", 1, 1))
        result = check_change(task(), source, "Proof: none (checking)\n")
        self.assertEqual(unproven_rows(result),
                         [("unproven-branch", "p/a.py", 3, "new refusal branch has no Proof line")])

    def test_no_report_or_allow_proof_reports_nothing(self):
        # Catches: a missing report or `allow: proof` still naming branches.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 1, 6))
        self.assertEqual(check_change(task(), source).unproven, [])
        result = check_change(task(allow=frozenset({"proof"})), source, "Proof: none (checking)\n")
        self.assertEqual(result.unproven, [])

    def test_proof_none_with_reason_still_names_the_branch(self):
        # Catches: `Proof: none (<reason>)` silencing the branch report.
        source = FakeChangeSource(changed=["p/a.py"], head_texts={"p/a.py": GUARD},
                                  diff=added_diff("p/a.py", 1, 6))
        result = check_change(task(), source, "Proof: none (no new check)\n")
        self.assertEqual(unproven_rows(result),
                         [("unproven-branch", "p/a.py", 3, "new refusal branch has no Proof line")])


if __name__ == "__main__":
    unittest.main()
