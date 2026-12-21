"""counts.py: test, assertion, duplicate, hidden-test and comment counts over diffs and source text."""
import sys
import unittest

from helpers import JOBS, JobRepos, git, job

if str(JOBS) not in sys.path:
    sys.path.insert(0, str(JOBS))
import counts  # noqa: E402


class TestCounts(JobRepos):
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
            rows = counts.count_tests(text)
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
        rows = counts.count_tests(diff)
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
        rows = counts.count_tests(diff)
        self.assertEqual(sum(r["added"] for r in rows), 4)
        self.assertEqual(sum(r["removed"] for r in rows), 0)
        self.assertEqual(len(rows), 4)

    def test_count_tests_ignores_non_test_files(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +0,0 @@\n"
                "-def test_x():\n")
        self.assertEqual(counts.count_tests(diff), [])

    def test_tests_command_counts_deleted_test_file(self):
        # Seed a test file on develop, then a branch that deletes it.
        self.task_commit("OMI-9", {"tests/test_a.py": "def test_one():\n    pass\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        path, _ = self.clone("OMI-1")
        (path / "tests" / "test_a.py").unlink()
        code, fin = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1",
                        "--message", "feat: OMI-1")
        self.assertEqual(code, 0, fin)
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["ok"])
        self.assertGreater(data["removed"], 0)

    def test_count_tests_content_line_not_header(self):
        # A removed line `-- comment` appears as `--- comment` inside the hunk; it must not
        # be taken as a `--- a/path` header for the following +-lines.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -1,2 +1,2 @@\n"
                "--- comment\n"
                "+def test_x():\n")
        self.assertEqual(counts.count_tests(diff),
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
        rows = counts.count_tests(diff)
        self.assertEqual(sum(r["asserts_removed"] for r in rows), 2)
        self.assertEqual(sum(r["asserts_added"] for r in rows), 3)

    def test_count_tests_assert_line_counts_once(self):
        # `assert expect(a)` matches ^\s*assert\b and \bexpect\s*\( (and assert(...)):
        # one diff line counts once regardless of how many patterns match.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -0,0 +1,2 @@\n"
                "+    assert expect(a)\n"
                "+    assert a == b\n")
        rows = counts.count_tests(diff)
        by_path = {r["path"]: r for r in rows}
        self.assertEqual(by_path["tests/test_a.py"]["asserts_added"], 2)
        self.assertEqual(by_path["tests/test_a.py"]["asserts_removed"], 0)

    def test_count_tests_asserts_non_test_file_not_counted(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -0,0 +1 @@\n"
                "+    assert a == b\n"
                "+    self.assertEqual(a, b)\n")
        rows = counts.count_tests(diff)
        self.assertEqual(rows, [])

    def test_duplicate_tests_finds_copy_and_ignores_docstring(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                '    """A different docstring."""\n'
                "    assert f(1) == 2\n")
        self.assertEqual(counts.duplicate_tests(text), [("test_two", "test_one")])

    def test_duplicate_tests_differs_by_literal_not_duplicate(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                "    assert f(1) == 3\n")
        self.assertEqual(counts.duplicate_tests(text), [])

    def test_tests_command_reports_new_duplicates(self):
        # Seed a single test on develop, then a branch adding a copy of it.
        body = "def test_one():\n    assert f(1) == 2\n"
        self.task_commit("OMI-9", {"tests/test_a.py": body})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        copy = body + "\ndef test_one_copy():\n    assert f(1) == 2\n"
        self.task_commit("OMI-1", {"tests/test_a.py": copy})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["asserts_removed"], 0)
        self.assertEqual(data["asserts_added"], 1)
        self.assertEqual(data["duplicates"],
                         [{"path": "tests/test_a.py", "test": "test_one_copy", "copy_of": "test_one"}])

    def test_tests_command_duplicate_already_on_base_not_reported(self):
        # Base already had the duplicate pair; branch changes other lines only.
        body = ("def test_one():\n    assert f(1) == 2\n\n"
                "def test_one_copy():\n    assert f(1) == 2\n")
        self.task_commit("OMI-9", {"tests/test_a.py": body})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        changed = body + "# comment\n"
        self.task_commit("OMI-1", {"tests/test_a.py": changed})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"], [])

    def test_tests_command_reports_only_new_duplicate_not_base_pair(self):
        # Base has pair (test_z, test_y) at end; branch adds test_b copying test_a near top.
        # Old branch_pairs[len(base_pairs):] would report the pre-existing (test_z, test_y).
        base = ("def test_a():\n    assert f(1) == 2\n\n"
                "def test_y():\n    assert g(3) == 4\n\n"
                "def test_z():\n    assert g(3) == 4\n")
        self.task_commit("OMI-9", {"tests/test_a.py": base})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        branch = ("def test_a():\n    assert f(1) == 2\n\n"
                  "def test_b():\n    assert f(1) == 2\n\n"
                  "def test_y():\n    assert g(3) == 4\n\n"
                  "def test_z():\n    assert g(3) == 4\n")
        self.task_commit("OMI-1", {"tests/test_a.py": branch})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"],
                         [{"path": "tests/test_a.py", "test": "test_b", "copy_of": "test_a"}])

    def test_duplicate_tests_same_body_in_different_classes_not_duplicate(self):
        text = ("class TestA(Base):\n    def test_roundtrip(self):\n        self.check()\n\n"
                "class TestB(Base):\n    def test_roundtrip(self):\n        self.check()\n")
        self.assertEqual(counts.duplicate_tests(text), [])

    def test_duplicate_tests_same_class_uses_qualified_names(self):
        text = ("class TestA(Base):\n    def test_y(self):\n        self.check()\n\n"
                "    def test_x(self):\n        self.check()\n")
        self.assertEqual(counts.duplicate_tests(text), [("TestA.test_x", "TestA.test_y")])

    def test_tests_command_base_removed_pair_after_fork_not_reported(self):
        pair = ("def test_one():\n    assert f(1) == 2\n\n"
                "def test_two():\n    assert f(1) == 2\n")
        self.task_commit("OMI-9", {"tests/test_a.py": pair})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        self.task_commit("OMI-1", {"tests/test_a.py": pair + "# comment\n"})  # forks with the pair
        self.task_commit("OMI-8", {"tests/test_a.py": "def test_one():\n    assert f(1) == 2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-8")[1]["ok"])
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"], [])

    def test_tests_command_base_added_pair_after_fork_own_copy_reported(self):
        seed = "def test_one():\n    assert f(1) == 2\n"
        self.task_commit("OMI-9", {"tests/test_a.py": seed})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        own = seed + "\ndef test_own():\n    assert f(1) == 2\n"
        self.task_commit("OMI-1", {"tests/test_a.py": own})  # forks before develop moves
        theirs = seed + "\ndef test_g():\n    assert g(3) == 4\n\ndef test_h():\n    assert g(3) == 4\n"
        self.task_commit("OMI-8", {"tests/test_a.py": theirs})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-8")[1]["ok"])
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"],
                         [{"path": "tests/test_a.py", "test": "test_own", "copy_of": "test_one"}])

    def test_tests_command_copy_above_base_pair_reports_only_copy(self):
        base = ("def test_y():\n    assert g(3) == 4\n\n"
                "def test_z():\n    assert g(3) == 4\n")
        self.task_commit("OMI-9", {"tests/test_a.py": base})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        self.task_commit("OMI-1", {"tests/test_a.py": "def test_new():\n    assert g(3) == 4\n\n" + base})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"],
                         [{"path": "tests/test_a.py", "test": "test_new", "copy_of": "test_y"}])

    def test_tests_command_copy_inserted_above_single_base_test(self):
        # F-118: base has one test; the branch inserts an equal test above it. The member not on the base
        # is the copy, not the base test the old fallback named.
        body = "def test_a():\n    assert f(1) == 2\n"
        self.task_commit("OMI-9", {"tests/test_a.py": body})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        branch = "def test_new():\n    assert f(1) == 2\n\n" + body
        self.task_commit("OMI-1", {"tests/test_a.py": branch})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["duplicates"],
                         [{"path": "tests/test_a.py", "test": "test_new", "copy_of": "test_a"}])

    def test_hidden_tests_lists_uncollectable_defs(self):
        # Catches: a test under `if __name__` or inside a function passing as collected.
        text = ("def test_a():\n    pass\n\n"
                "class Foo:\n    def test_b(self):\n        pass\n\n"
                "if __name__ == \"__main__\":\n    def test_c():\n        pass\n    unittest.main()\n\n"
                "def helper():\n    def test_d():\n        pass\n    async def test_f():\n        pass\n\n"
                "class Foo:\n    class Bar:\n        def test_e(self):\n            pass\n")
        self.assertEqual(counts.hidden_tests(text),
                         [("test_c", 9), ("test_d", 14), ("test_f", 16), ("test_e", 21)])

    def test_hidden_tests_other_module_blocks_are_collected(self):
        # Catches: a test under a platform `if` or try/else (run on import, so collected) refused.
        text = ("if sys.platform == \"linux\":\n    def test_x():\n        pass\n\n"
                "try:\n    import y\nexcept ImportError:\n    pass\nelse:\n    def test_y():\n        pass\n")
        self.assertEqual(counts.hidden_tests(text), [])

    def test_hidden_tests_match_try_star_and_main_else_are_collected(self):
        # Catches: match cases, try/except* and the else of an `if __name__` guard (all run on import) refused.
        text = ("match x:\n    case 1:\n        def test_m():\n            pass\n\n"
                "try:\n    pass\nexcept* ValueError:\n    def test_t():\n        pass\n\n"
                "if __name__ == \"__main__\":\n    pass\nelse:\n    def test_o():\n        pass\n")
        self.assertEqual(counts.hidden_tests(text), [])

    def test_hidden_tests_class_body_blocks_are_collected(self):
        # Catches: a test under an `if`/try block in a class body refused, though pytest collects it.
        text = ("class T(unittest.TestCase):\n    if sys.version_info >= (3, 8):\n        def test_new(self):\n            pass\n\n"
                "class V:\n    try:\n        import y\n    except ImportError:\n        pass\n    else:\n"
                "        def test_json(self):\n            pass\n")
        self.assertEqual(counts.hidden_tests(text), [])

    def test_hidden_tests_nested_class_in_class_stays_hidden(self):
        text = "class T:\n    class U:\n        def test_e(self):\n            pass\n"
        self.assertEqual(counts.hidden_tests(text), [("test_e", 3)])

    def test_hidden_tests_main_guard_needs_eq(self):
        # Catches: `if __name__ != "__main__":` (runs on import) reported as hidden.
        text = "if __name__ != \"__main__\":\n    def test_x():\n        pass\n"
        self.assertEqual(counts.hidden_tests(text), [])

    def test_hidden_tests_main_guard_noteq_else_is_hidden(self):
        # Catches: the `else` of `if __name__ != "__main__":` (script-only) reported as collected.
        text = "if __name__ != \"__main__\":\n    pass\nelse:\n    def test_x():\n        pass\n"
        self.assertEqual(counts.hidden_tests(text), [("test_x", 4)])

    def test_hidden_tests_unparsable_is_empty(self):
        self.assertEqual(counts.hidden_tests("def test_a(:\n"), [])

    def test_tests_command_reports_new_hidden_tests_only(self):
        base = "def test_old():\n    pass\n\ndef helper():\n    def test_known():\n        pass\n"
        self.task_commit("OMI-9", {"tests/test_a.py": base})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        branch = base + "\nif __name__ == \"__main__\":\n    def test_c():\n        pass\n"
        self.task_commit("OMI-1", {"tests/test_a.py": branch})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["hidden_tests"], [{"path": "tests/test_a.py", "test": "test_c", "line": 9}])

    def test_tests_command_reports_added_test_files(self):
        # Catches: a newly added test file not reported, so the gate cannot see it runs nowhere (OMI-360).
        self.task_commit("OMI-9", {"tests/test_a.py": "def test_one():\n    pass\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        self.task_commit("OMI-1", {"tests/test_b.py": "def test_two():\n    pass\n",
                                   "tests/web/x.test.mjs": "test('x', () => {})\n",
                                   "src/app.py": "def test_nope():\n    pass\n"})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["added_test_files"], ["tests/test_b.py", "tests/web/x.test.mjs"])

    def test_tests_command_added_test_files_skip_helpers_and_fixtures(self):
        # Catches: a new helper/fixture under tests/ (name matching no test glob) being reported as an
        # added test file and stopping the gate for main for no reason.
        self.task_commit("OMI-9", {"tests/test_a.py": "def test_one():\n    pass\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        self.task_commit("OMI-1", {"tests/fixtures/page.mjs": "export const page = 1\n",
                                   "tests/helpers.py": "def helper():\n    pass\n",
                                   "tests/test_new.py": "def test_new():\n    pass\n"})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["added_test_files"], ["tests/test_new.py"])

    def test_tests_command_reports_browser_files_on_branch(self):
        # Catches: a *.browser.mjs smoke test the branch tracks never running in the gate (OMI-361):
        # nothing reported it, so a web task got the browser image but no browser step.
        self.task_commit("OMI-9", {"tests/test_a.py": "def test_one():\n    pass\n",
                                   "tests/e2e/web/page_smoke.browser.mjs": "test('smoke', () => {})\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-9")[1]["ok"])
        self.task_commit("OMI-1", {"tests/deep/nested/other.browser.mjs": "test('other', () => {})\n",
                                   "tests/page.mjs": "export const x = 1\n",
                                   "tests/check.browser.js": "test('no', () => {})\n"})
        code, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["browser_files"],
                         ["tests/deep/nested/other.browser.mjs",
                          "tests/e2e/web/page_smoke.browser.mjs"])


class CountComments(JobRepos):
    @staticmethod
    def _diff(*parts):
        return "".join(f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n{body}" for p, body in parts)

    def test_comment_moved_between_files_counts_both_sides(self):
        # Catches: a comment dropped while a function moves, passing as a pure move.
        diff = self._diff(("a.py", "-# Not Path.glob: on Windows it differs\n"),
                          ("b.py", "+# Not Path.glob: on Windows it differs\n"))
        got = counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (1, 1))
        self.assertEqual(got["files"]["a.py"]["comments_removed"], 1)
        self.assertEqual(got["files"]["b.py"]["comments_added"], 1)

    def test_docstring_line_is_a_comment(self):
        got = counts.count_comments(self._diff(("a.py", '-    """Docstring."""\n')))
        self.assertEqual(got["comments_removed"], 1)

    def test_js_slash_comment_counts(self):
        got = counts.count_comments(self._diff(("a.js", "-  // note\n")))
        self.assertEqual(got["comments_removed"], 1)

    def test_shortcut_marker_counts_in_both(self):
        got = counts.count_comments(self._diff(("a.py", "-    # shortcut: 100 rows, paginate\n")))
        self.assertEqual((got["comments_removed"], got["shortcuts_removed"]), (1, 1))
        self.assertEqual((got["comments_added"], got["shortcuts_added"]), (0, 0))

    def test_hash_inside_string_and_shebang_do_not_count(self):
        diff = self._diff(("a.py", '-x = "#"\n-#!/usr/bin/env python3\n+y = "// no"\n'))
        got = counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (0, 0))

    def test_test_files_count_too(self):
        diff = self._diff(("tests/test_a.py", "-    # Catches: x\n"), ("tests/test_b.py", "+    # Catches: x\n"))
        got = counts.count_comments(diff)
        self.assertEqual((got["comments_removed"], got["comments_added"]), (1, 1))

    def test_markdown_heading_and_non_comment_hash_lines_do_not_count(self):
        # Catches: a removed `## Heading` or `#[derive]` refused as a lost comment.
        diff = self._diff(("SKILL.md", "-## Steps\n"), ("a.rs", "-#[derive(Debug)]\n"),
                          ("a.c", "-#include <x.h>\n"), ("a.py", "-# real comment\n"))
        got = counts.count_comments(diff)
        self.assertEqual(got["comments_removed"], 1)
        self.assertEqual(list(got["files"]), ["a.py"])

    def test_lockfiles_are_skipped(self):
        got = counts.count_comments(self._diff(("uv.lock", "-# generated\n")))
        self.assertEqual(got["comments_removed"], 0)

    def test_deleted_file_counts_removed(self):
        diff = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-# gone\n"
        self.assertEqual(counts.count_comments(diff)["files"]["a.py"]["comments_removed"], 1)

    def test_tests_command_reports_comment_counts(self):
        self.task_commit("OMI-1", {"a.py": "# note\nx = 1\n"})
        _, data = self.gate("tests", "--branch", "task/OMI-1")
        self.assertEqual((data["comments_added"], data["comments_removed"]), (1, 0))
        self.assertEqual(data["comment_files"]["a.py"]["comments_added"], 1)


if __name__ == "__main__":
    unittest.main()
