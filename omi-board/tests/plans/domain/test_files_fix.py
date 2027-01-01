"""plans.domain.files_fix: append a flagged test to its task's Files list, once."""
import unittest

from omi_board.plans.domain.files_fix import add_tests

MODULE = "omi-board/scripts/omi_board/items.py"
TEST = "omi-board/tests/test_c.py"

PLAN = """# P Plan

### Task 1: A

**Files:**
- Modify: `omi-board/scripts/omi_board/items.py`
- Test: `omi-board/tests/test_a.py`
- Unaffected: `omi-board/tests/test_b.py` (fixtures only)

**Depends:** none

### Task 2: B

**Files:**
- Modify: `b.py`

**Depends:** Task 1
"""

FINDING = {"task": 1, "test": TEST, "module": MODULE}


class AddTests(unittest.TestCase):
    def test_one_finding_gives_one_test_line_at_end_of_files_list(self):
        fixed, _ = add_tests(PLAN, [FINDING], {1})
        # Catches: the line landing outside the Files list (after **Depends:**) or a reworded line.
        self.assertEqual(fixed, PLAN.replace(
            "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n",
            "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n"
            f"- Test: `{TEST}` (uses {MODULE})\n"))

    def test_second_run_adds_nothing(self):
        once, _ = add_tests(PLAN, [FINDING], {1})
        self.assertEqual(add_tests(once, [FINDING], {1}), (once, []))

    def test_tasks_outside_the_range_are_untouched(self):
        self.assertEqual(add_tests(PLAN, [FINDING], {2}), (PLAN, []))
        self.assertEqual(add_tests(PLAN, [FINDING], set()), (PLAN, []))

    def test_same_test_once_even_for_two_modules(self):
        other = {"task": 1, "test": TEST, "module": "other.py"}
        fixed, _ = add_tests(PLAN, [FINDING, other, dict(FINDING)], {1})
        self.assertEqual(fixed.count(f"- Test: `{TEST}`"), 1)
        self.assertIn(f"- Test: `{TEST}` (uses {MODULE})\n", fixed)

    def test_test_already_in_files_is_not_added_again(self):
        self.assertEqual(add_tests(PLAN, [{"task": 1, "test": "omi-board/tests/test_a.py",
                                            "module": MODULE}], {1}), (PLAN, []))

    def test_non_test_findings_are_ignored(self):
        folder = {"task": 1, "step": "4", "folder": "omi-squad/tests"}
        serial = {"task": 1, "step": "4", "serial": True}
        step_file = {"task": 1, "kind": "step-file", "path": TEST}
        self.assertEqual(add_tests(PLAN, [folder, serial, step_file], {1}), (PLAN, []))

    def test_a_line_is_added_to_the_sub_task(self):
        plan = """# P Plan

### Task 5: A

**Files:**
- Modify: `omi-board/scripts/omi_board/items.py`

### Task 5.1: Part

**Files:**
- Modify: `b.py`

### Task 5.2: Other

**Files:**
- Modify: `c.py`
"""
        fixed, inserted = add_tests(plan, [{"task": "5.1", "test": TEST, "module": MODULE}], {"5.1"})
        self.assertEqual(inserted, [("5.1", TEST)])
        self.assertEqual(fixed, plan.replace(
            "- Modify: `b.py`\n",
            f"- Modify: `b.py`\n- Test: `{TEST}` (uses {MODULE})\n"))

    def test_other_lines_unchanged_and_no_trailing_newline_kept(self):
        plan = PLAN.rstrip("\n")
        fixed, _ = add_tests(plan, [FINDING], {1})
        self.assertTrue(fixed.endswith("**Depends:** Task 1"))
        for line in PLAN.splitlines():
            self.assertIn(line, fixed.splitlines())


if __name__ == "__main__":
    unittest.main()
