"""diff_counts: test, assertion and comment counts over a diff."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain import diff_counts


class CountTests(unittest.TestCase):
    def test_count_tests_python_moved_file_nets_zero(self):
        def header(old, new):
            return (f"diff --git a/{old} b/{new}\n"
                    f"--- a/{old}\n+++ b/{new}\n@@ -1 +1 @@\n")
        diff = (header("tests/test_a.py", "tests/test_a.py")
                + "-def test_one():\n-def test_two():\n"
                + header("tests/e2e/test_a.py", "tests/e2e/test_a.py")
                + "+def test_one():\n+def test_two():\n")
        # deleted-file header form: --- a/tests/test_a.py, +++ /dev/null
        diff2 = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                 "--- a/tests/test_a.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n"
                 "-def test_one():\n-def test_two():\n"
                 "diff --git a/tests/e2e/test_a.py b/tests/e2e/test_a.py\n"
                 "--- /dev/null\n+++ b/tests/e2e/test_a.py\n@@ -0,0 +1,2 @@\n"
                 "+def test_one():\n+def test_two():\n")
        for text in (diff, diff2):
            rows = diff_counts.count_tests(text)
            self.assertEqual(sum(r["removed"] for r in rows), 2)
            self.assertEqual(sum(r["added"] for r in rows), 2)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows, sorted(rows, key=lambda r: r["path"]))
            self.assertIn({"path": "tests/test_a.py", "removed": 2, "added": 0,
                           "asserts_removed": 0, "asserts_added": 0}, rows)
            self.assertIn({"path": "tests/e2e/test_a.py", "removed": 0, "added": 2,
                           "asserts_removed": 0, "asserts_added": 0}, rows)

    def test_count_tests_deleted_file(self):
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ /dev/null\n@@ -1,3 +0,0 @@\n"
                "-def test_one():\n-def test_two():\n-async def test_three():\n")
        rows = diff_counts.count_tests(diff)
        self.assertEqual(rows, [{"path": "tests/test_a.py", "removed": 3, "added": 0,
                                 "asserts_removed": 0, "asserts_added": 0}])

    def test_count_tests_js_go_dotnet(self):
        diff = ("diff --git a/tests/foo.test.js b/tests/foo.test.js\n"
                "--- a/tests/foo.test.js\n+++ b/tests/foo.test.js\n@@ -0,0 +1 @@\n"
                "+test('one', () => {})\n"
                "diff --git a/tests/bar.test.mjs b/tests/bar.test.mjs\n"
                "--- a/tests/bar.test.mjs\n+++ b/tests/bar.test.mjs\n@@ -0,0 +1 @@\n"
                "+it.only('two', () => {})\n"
                "diff --git a/foo_test.go b/foo_test.go\n"
                "--- a/foo_test.go\n+++ b/foo_test.go\n@@ -0,0 +1 @@\n"
                "+func TestX(t *testing.T) {}\n"
                "diff --git a/FooTests.cs b/FooTests.cs\n"
                "--- a/FooTests.cs\n+++ b/FooTests.cs\n@@ -0,0 +1 @@\n"
                "+[Fact]\n")
        rows = diff_counts.count_tests(diff)
        self.assertEqual(sum(r["added"] for r in rows), 4)
        self.assertEqual(sum(r["removed"] for r in rows), 0)
        self.assertEqual(len(rows), 4)

    def test_count_tests_ignores_non_test_files(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +0,0 @@\n"
                "-def test_x():\n")
        self.assertEqual(diff_counts.count_tests(diff), [])

    def test_count_tests_content_line_not_header(self):
        # A removed line `-- comment` appears as `--- comment` inside the hunk; it must not
        # be taken as a `--- a/path` header for the following +-lines.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -1,2 +1,2 @@\n"
                "--- comment\n"
                "+def test_x():\n")
        self.assertEqual(diff_counts.count_tests(diff),
                         [{"path": "tests/test_a.py", "removed": 0, "added": 1,
                           "asserts_removed": 0, "asserts_added": 0}])

    def test_count_tests_asserts_moved_with_extra(self):
        # Moves a test with 2 asserts to another file and adds 1 assert there:
        # raw totals removed 2, added 3 (net +1). Ruling: plan's "added 1" read as net.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -1,3 +0,0 @@\n"
                "-def test_one():\n-    assert a == 1\n-    assert b == 2\n"
                "diff --git a/tests/e2e/test_a.py b/tests/e2e/test_a.py\n"
                "--- /dev/null\n+++ b/tests/e2e/test_a.py\n@@ -0,0 +1,4 @@\n"
                "+def test_one():\n+    assert a == 1\n+    assert b == 2\n+    assert c == 3\n")
        rows = diff_counts.count_tests(diff)
        self.assertEqual(sum(r["asserts_removed"] for r in rows), 2)
        self.assertEqual(sum(r["asserts_added"] for r in rows), 3)

    def test_count_tests_assert_line_counts_once(self):
        # `assert expect(a)` matches ^\s*assert\b and \bexpect\s*\( (and assert(...)):
        # one diff line counts once regardless of how many patterns match.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -0,0 +1,2 @@\n"
                "+    assert expect(a)\n"
                "+    assert a == b\n")
        rows = diff_counts.count_tests(diff)
        by_path = {r["path"]: r for r in rows}
        self.assertEqual(by_path["tests/test_a.py"]["asserts_added"], 2)
        self.assertEqual(by_path["tests/test_a.py"]["asserts_removed"], 0)

    def test_count_tests_asserts_non_test_file_not_counted(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -0,0 +1 @@\n"
                "+    assert a == b\n"
                "+    self.assertEqual(a, b)\n")
        rows = diff_counts.count_tests(diff)
        self.assertEqual(rows, [])


class CountComments(unittest.TestCase):
    @staticmethod
    def _diff(*parts):
        return "".join(f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n{body}" for p, body in parts)

    def test_comment_moved_between_files_counts_both_sides(self):
        # Catches: a comment dropped while a function moves, passing as a pure move.
        diff = self._diff(("a.py", "-# Not Path.glob: on Windows it differs\n"),
                          ("b.py", "+# Not Path.glob: on Windows it differs\n"))
        got = diff_counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (1, 1))
        self.assertEqual(got["files"]["a.py"]["comments_removed"], 1)
        self.assertEqual(got["files"]["b.py"]["comments_added"], 1)

    def test_docstring_line_is_a_comment(self):
        got = diff_counts.count_comments(self._diff(("a.py", '-    """Docstring."""\n')))
        self.assertEqual(got["comments_removed"], 1)

    def test_js_slash_comment_counts(self):
        got = diff_counts.count_comments(self._diff(("a.js", "-  // note\n")))
        self.assertEqual(got["comments_removed"], 1)

    def test_shortcut_marker_counts_in_both(self):
        got = diff_counts.count_comments(self._diff(("a.py", "-    # shortcut: 100 rows, paginate\n")))
        self.assertEqual((got["comments_removed"], got["shortcuts_removed"]), (1, 1))
        self.assertEqual((got["comments_added"], got["shortcuts_added"]), (0, 0))

    def test_hash_inside_string_and_shebang_do_not_count(self):
        diff = self._diff(("a.py", '-x = "#"\n-#!/usr/bin/env python3\n+y = "// no"\n'))
        got = diff_counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (0, 0))

    def test_test_files_count_too(self):
        diff = self._diff(("tests/test_a.py", "-    # Catches: x\n"), ("tests/test_b.py", "+    # Catches: x\n"))
        got = diff_counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (1, 1))

    def test_markdown_heading_and_non_comment_hash_lines_do_not_count(self):
        # Catches: a removed `## Heading` or `#[derive]` refused as a lost comment.
        diff = self._diff(("SKILL.md", "-## Steps\n"), ("a.rs", "-#[derive(Debug)]\n"),
                          ("a.c", "-#include <x.h>\n"), ("a.py", "-# real comment\n"))
        got = diff_counts.count_comments(diff)
        self.assertEqual(got["comments_removed"], 1)
        self.assertEqual(list(got["files"]), ["a.py"])

    def test_lockfiles_are_skipped(self):
        got = diff_counts.count_comments(self._diff(("uv.lock", "-# generated\n")))
        self.assertEqual(got["comments_removed"], 0)

    def test_deleted_file_counts_removed(self):
        diff = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-# gone\n"
        self.assertEqual(diff_counts.count_comments(diff)["files"]["a.py"]["comments_removed"], 1)


class TestFiles(unittest.TestCase):
    def test_helpers_and_fixtures_do_not_match_a_test_glob(self):
        # Catches: a helper or fixture under tests/ taken for a test file of its own.
        self.assertTrue(diff_counts.matches_test_glob("tests/test_new.py"))
        self.assertFalse(diff_counts.matches_test_glob("tests/helpers.py"))
        self.assertFalse(diff_counts.matches_test_glob("tests/fixtures/page.mjs"))

    def test_is_test_file_by_folder_or_name(self):
        self.assertTrue(diff_counts.is_test_file("tests/helpers.py"))
        self.assertTrue(diff_counts.is_test_file("api/x_test.go"))
        self.assertFalse(diff_counts.is_test_file("src/app.py"))
        self.assertFalse(diff_counts.is_test_file(None))
