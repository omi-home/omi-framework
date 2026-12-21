"""gate_job.py on real git repos: the same script runs inside the containers."""
import sys
import unittest

from helpers import JOBS, JobRepos, git, job

if str(JOBS) not in sys.path:
    sys.path.insert(0, str(JOBS))
import gate_job  # noqa: E402


class GateJob(JobRepos):
    def test_scope_outside(self):
        # Review Focus 4: a file outside Files fails the gate, whatever the tests say.
        self.task_commit("OMI-1", {"a.txt": "1\n", "b.txt": "2\n"})
        code, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual(code, 0)
        self.assertEqual((data["ok"], data["outside"]), (False, ["b.txt"]))
        _, ok = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt", "b.txt")
        self.assertTrue(ok["ok"])

    def test_scope_patch_id_survives_rebase(self):
        # Catches: patch_id missing from scope, or changing when develop moves with unrelated commits.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, before = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertTrue(before.get("patch_id"))
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-1")[1]["ok"])
        _, after = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual(after.get("patch_id"), before["patch_id"])
        _, empty = self.gate("scope", "--branch", "develop", "--files", "a.txt")
        self.assertIsNone(empty.get("patch_id"))

    def test_scope_folder_entry(self):
        self.task_commit("OMI-1", {"a/fixtures/x.jsonl": "1\n", "a/other.py": "2\n"})
        _, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a/fixtures/")
        self.assertEqual((data["ok"], data["outside"]), (False, ["a/other.py"]))
        _, ok = self.gate("scope", "--branch", "task/OMI-1", "--files", "a/fixtures/", "a/other.py")
        self.assertTrue(ok["ok"])

    def test_rebase_noop_and_linear(self):
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertTrue(data["noop"])
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertFalse(data["noop"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), data["head_sha"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-1")[1]["ok"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_rebase_lockfile_regenerated(self):
        # Review Focus 3: a conflict only in a lockfile is regenerated, not merged as text.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        cmd = sys.executable + " -c \"open('go.sum','w').write('regen')\""
        _, data = self.gate("rebase", "--branch", "task/OMI-1", env={"OMI_LOCKFILE_CMD_go.sum": cmd})
        self.assertTrue(data["ok"], data)
        self.assertEqual(git(self.hub, "show", "task/OMI-1:go.sum"), "regen")

    def test_lockfile_command_fails_aborts_cleanly(self):
        # Catches: a failing regeneration leaving the gate clone stuck mid-rebase for the next task.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        code, data = self.gate("rebase", "--branch", "task/OMI-1",
                               env={"OMI_LOCKFILE_CMD_go.sum": f"{sys.executable} -c \"raise SystemExit(4)\""})
        self.assertEqual(code, 1)
        self.assertIn("failed", data["error"])
        self.assertFalse((self.tmp / "gate" / ".git" / "rebase-merge").exists())
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)

    def test_rebase_real_conflict_aborts(self):
        # Review Focus 3: any other conflict aborts and leaves the branch exactly as it was.
        self.task_commit("OMI-1", {"a.txt": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"a.txt": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertFalse(data["ok"])
        self.assertEqual(data["conflicts"], ["a.txt"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")

    def test_ff_only_moves_forward(self):
        # Review Focus 2: develop on the hub only ever moves by fast-forward.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        code, first = self.gate("ff", "--branch", "task/OMI-1")
        self.assertEqual(code, 0)
        self.assertTrue(first["ok"])
        self.assertEqual(git(self.hub, "rev-parse", "develop"), first["develop_sha"])
        self.assertNotIn("task/OMI-1", git(self.hub, "branch"))
        _, second = self.gate("ff", "--branch", "task/OMI-2")
        self.assertEqual(second, {"ok": False, "error": "develop moved"})
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        log = git(self.hub, "log", "--format=%s", "develop").splitlines()
        self.assertEqual(log[:2], ["feat: OMI-2", "feat: OMI-1"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_verify_logs(self):
        log = self.tmp / "logs" / "gate.log"
        code, data = job("gate_job", "verify", "--cwd", self.tmp, "--log", log, "--",
                         f"{sys.executable} -c \"import sys; print('x'); sys.exit(3)\"")
        self.assertEqual(code, 0)
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit"], 3)
        self.assertIn("x", data["tail"])
        self.assertIn("x", log.read_text(encoding="utf-8"))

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
            rows = gate_job.count_tests(text)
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
        rows = gate_job.count_tests(diff)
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
        rows = gate_job.count_tests(diff)
        self.assertEqual(sum(r["added"] for r in rows), 4)
        self.assertEqual(sum(r["removed"] for r in rows), 0)
        self.assertEqual(len(rows), 4)

    def test_count_tests_ignores_non_test_files(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +0,0 @@\n"
                "-def test_x():\n")
        self.assertEqual(gate_job.count_tests(diff), [])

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
        self.assertEqual(gate_job.count_tests(diff),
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
        rows = gate_job.count_tests(diff)
        self.assertEqual(sum(r["asserts_removed"] for r in rows), 2)
        self.assertEqual(sum(r["asserts_added"] for r in rows), 3)

    def test_count_tests_assert_line_counts_once(self):
        # `assert expect(a)` matches ^\s*assert\b and \bexpect\s*\( (and assert(...)):
        # one diff line counts once regardless of how many patterns match.
        diff = ("diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n@@ -0,0 +1,2 @@\n"
                "+    assert expect(a)\n"
                "+    assert a == b\n")
        rows = gate_job.count_tests(diff)
        by_path = {r["path"]: r for r in rows}
        self.assertEqual(by_path["tests/test_a.py"]["asserts_added"], 2)
        self.assertEqual(by_path["tests/test_a.py"]["asserts_removed"], 0)

    def test_count_tests_asserts_non_test_file_not_counted(self):
        diff = ("diff --git a/src/app.py b/src/app.py\n"
                "--- a/src/app.py\n+++ b/src/app.py\n@@ -0,0 +1 @@\n"
                "+    assert a == b\n"
                "+    self.assertEqual(a, b)\n")
        rows = gate_job.count_tests(diff)
        self.assertEqual(rows, [])

    def test_duplicate_tests_finds_copy_and_ignores_docstring(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                '    """A different docstring."""\n'
                "    assert f(1) == 2\n")
        self.assertEqual(gate_job.duplicate_tests(text), [("test_two", "test_one")])

    def test_duplicate_tests_differs_by_literal_not_duplicate(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                "    assert f(1) == 3\n")
        self.assertEqual(gate_job.duplicate_tests(text), [])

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
        self.assertEqual(gate_job.duplicate_tests(text), [])

    def test_duplicate_tests_same_class_uses_qualified_names(self):
        text = ("class TestA(Base):\n    def test_y(self):\n        self.check()\n\n"
                "    def test_x(self):\n        self.check()\n")
        self.assertEqual(gate_job.duplicate_tests(text), [("TestA.test_x", "TestA.test_y")])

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
        self.assertEqual(gate_job.hidden_tests(text),
                         [("test_c", 9), ("test_d", 14), ("test_f", 16), ("test_e", 21)])

    def test_hidden_tests_other_module_blocks_are_collected(self):
        # Catches: a test under a platform `if` or try/else (run on import, so collected) refused.
        text = ("if sys.platform == \"linux\":\n    def test_x():\n        pass\n\n"
                "try:\n    import y\nexcept ImportError:\n    pass\nelse:\n    def test_y():\n        pass\n")
        self.assertEqual(gate_job.hidden_tests(text), [])

    def test_hidden_tests_match_try_star_and_main_else_are_collected(self):
        # Catches: match cases, try/except* and the else of an `if __name__` guard (all run on import) refused.
        text = ("match x:\n    case 1:\n        def test_m():\n            pass\n\n"
                "try:\n    pass\nexcept* ValueError:\n    def test_t():\n        pass\n\n"
                "if __name__ == \"__main__\":\n    pass\nelse:\n    def test_o():\n        pass\n")
        self.assertEqual(gate_job.hidden_tests(text), [])

    def test_hidden_tests_class_body_blocks_are_collected(self):
        # Catches: a test under an `if`/try block in a class body refused, though pytest collects it.
        text = ("class T(unittest.TestCase):\n    if sys.version_info >= (3, 8):\n        def test_new(self):\n            pass\n\n"
                "class V:\n    try:\n        import y\n    except ImportError:\n        pass\n    else:\n"
                "        def test_json(self):\n            pass\n")
        self.assertEqual(gate_job.hidden_tests(text), [])

    def test_hidden_tests_nested_class_in_class_stays_hidden(self):
        text = "class T:\n    class U:\n        def test_e(self):\n            pass\n"
        self.assertEqual(gate_job.hidden_tests(text), [("test_e", 3)])

    def test_hidden_tests_main_guard_needs_eq(self):
        # Catches: `if __name__ != "__main__":` (runs on import) reported as hidden.
        text = "if __name__ != \"__main__\":\n    def test_x():\n        pass\n"
        self.assertEqual(gate_job.hidden_tests(text), [])

    def test_hidden_tests_unparsable_is_empty(self):
        self.assertEqual(gate_job.hidden_tests("def test_a(:\n"), [])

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

    def test_bad_branch_is_error_json(self):
        code, data = self.gate("rebase", "--branch", "task/missing")
        self.assertEqual(code, 1)
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()
