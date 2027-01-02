"""plans.domain.task_size: warnings for a task with too many source files or Interface rules."""
import unittest

from omi_board.plans.domain.plan_parser import parse_plan
from omi_board.plans.domain.task_size import size_warnings


def _plan(files=(), interfaces=(), size=None, number=3, interfaces_line="**Interfaces:**"):
    lines = ["# P Plan", "", f"### Task {number}: T", "", "**Files:**"]
    lines += [f"- Modify: `{p}`" for p in files]
    lines += ["", "**Depends:** none · **Risk:** low · **Level:** low", ""]
    if size is not None:
        lines += [size, ""]
    if interfaces:
        lines += [interfaces_line, *interfaces, ""]
    lines += ["- [ ] **Step 1: Do it**", ""]
    return parse_plan("\n".join(lines))


def _sources(n, prefix="pkg"):
    return [f"{prefix}/f{i}.py" for i in range(n)]


def _rules(n):
    return [f"- `f{i}()` in `pkg/f{i}.py`" for i in range(n)]


def _warning(number, sources, rules):
    return (f"Task {number}: {sources} source files (limit 4), {rules} rules (limit 12):"
            " split it, or add '**Size:** <reason>'")


class TaskSize(unittest.TestCase):
    def test_four_source_files_and_twelve_rules_have_no_warning(self):
        self.assertEqual(size_warnings(_plan(_sources(4), _rules(12))), [])

    def test_five_source_files_and_two_rules_warn_with_both_numbers(self):
        self.assertEqual(size_warnings(_plan(_sources(5), _rules(2))), [_warning(3, 5, 2)])

    def test_one_source_file_and_thirteen_rules_warns_with_both_numbers(self):
        self.assertEqual(size_warnings(_plan(_sources(1), _rules(13))), [_warning(3, 1, 13)])

    def test_size_with_a_reason_silences_the_warning(self):
        self.assertEqual(size_warnings(_plan(_sources(5), _rules(2), "**Size:** one rename in five files")), [])

    def test_size_without_a_reason_still_warns(self):
        self.assertEqual(size_warnings(_plan(_sources(5), _rules(2), "**Size:**")),
                         [_warning(3, 5, 2)])

    def test_tests_and_docs_do_not_count_as_source_files(self):
        files = _sources(3) + [f"pkg/tests/test_{i}.py" for i in range(4)] + [
            "pkg/docs/a.md", "docs/b.md"]
        self.assertEqual(size_warnings(_plan(files, _rules(2))), [])

    def test_three_modules_and_their_three_test_ts_files_have_no_warning(self):
        files = [f"pkg/{name}.ts" for name in ("a", "b", "c")] + [
            f"pkg/{name}.test.ts" for name in ("a", "b", "c")]
        self.assertEqual(size_warnings(_plan(files, _rules(2))), [])

    def test_rules_count_star_numbered_and_table_rows_without_header_or_separator(self):
        table = ["| name | meaning |", "|---|---|", "| one | first |", "| two | second |", "| three | third |"]
        interfaces = ["* `a()`", "  - `b()`", "  1. `c()`", *_rules(6), *table]
        self.assertEqual(size_warnings(_plan(_sources(1), interfaces)), [])
        self.assertEqual(size_warnings(_plan(_sources(1), interfaces + ["- `extra()`"])),
                         [_warning(3, 1, 13)])

    def test_interfaces_line_with_text_starts_the_rules_and_counts_as_none(self):
        plan = _plan(_sources(1), _rules(13), interfaces_line="**Interfaces:** short sentences.")
        self.assertEqual(size_warnings(plan), [_warning(3, 1, 13)])

    def test_fenced_lines_and_steps_do_not_count_as_rules(self):
        interfaces = _rules(12) + ["```python", "- `f13()`", "* `f14()`", "```"]
        self.assertEqual(size_warnings(_plan(_sources(1), interfaces)), [])

    def test_a_group_has_no_size(self):
        plan = parse_plan(
            "# P Plan\n\n### Task 5: A group\n\n**Files:**\n- Modify: `pkg/f.py`\n\n"
            "**Interfaces:**\n" + "\n".join(_rules(13)) + "\n\n"
            "### Task 5.1: A part\n\n**Files:**\n- Modify: `pkg/g.py`\n")
        self.assertEqual(size_warnings(plan), [])

    def test_warnings_are_in_task_order_and_only_for_oversized_tasks(self):
        plan = {
            "tasks": [
                {"number": 1, "files": [("modify", p) for p in _sources(5)],
                 "body": "**Interfaces:**\n- `a()`\n\n- [ ] **Step 1: A**"},
                {"number": 2, "files": [("modify", p) for p in _sources(1)],
                 "body": "**Interfaces:**\n- `a()`\n\n- [ ] **Step 1: B**"},
                {"number": 3, "files": [("modify", p) for p in _sources(1)],
                 "body": "**Interfaces:**\n" + "\n".join(_rules(13)) + "\n\n- [ ] **Step 1: C**"},
            ]
        }
        self.assertEqual(size_warnings(plan), [_warning(1, 5, 1), _warning(3, 1, 13)])


if __name__ == "__main__":
    unittest.main()
