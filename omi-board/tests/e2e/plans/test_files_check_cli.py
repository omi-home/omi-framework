"""`files-check` end to end: JSON output and no board lock."""
import tempfile
import unittest
from pathlib import Path

from helpers import (CHECK_MODULE as ITEMS, CHECK_PLAN as PLAN, make_check_repo as _repo, make_root, run_cli,
                     run_cli_json)
from omi_board.plans.domain.run_steps import line


class Check(unittest.TestCase):
    def test_files_check_needs_no_board_lock(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
            run_cli_json(root, "list")   # creates the board
            holder = sqlite3.connect(root / ".omi/board/board.db", isolation_level=None)
            holder.execute("BEGIN IMMEDIATE")
            try:
                out = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
            finally:
                holder.execute("ROLLBACK"); holder.close()
        self.assertEqual(len(out["missing"]), 1)

    def test_task_filter_leaves_out_other_tasks_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            two = PLAN + ("\n### Task 2: B\n\n**Files:**\n"
                          f"- Modify: `{ITEMS}`\n"
                          "- Test: `omi-board/tests/test_a.py`, `omi-board/tests/test_c.py`\n")
            (root / "docs/plans/p.md").write_text(two, encoding="utf-8")
            out = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r", "--task", "2")
        self.assertEqual([f["task"] for f in out["missing"]], [2])

    def test_task_and_tasks_take_a_sub_task(self):
        sub_plan = ("# P Plan\n\n### Task 5: A group\n\n**Files:**\n"
                    f"- Modify: `{ITEMS}`\n\n"
                    "### Task 5.1: A part\n\n**Files:**\n"
                    f"- Modify: `{ITEMS}`\n- Test: `omi-board/tests/test_a.py`\n"
                    "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text(sub_plan, encoding="utf-8")
            by_task = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r", "--task", "5.1")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                     "--fix", "--tasks", "5.1")
            fixed = plan_file.read_text(encoding="utf-8")
            code_task, _, err_task = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                             "--task", "5.1.2")
            code_tasks, _, err_tasks = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                               "--tasks", "5.1-5.2")
            code_tasks_312, _, err_tasks_312 = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                                       "--tasks", "5.1.2")
            code_tasks_50, _, err_tasks_50 = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                                     "--tasks", "5.0")
        self.assertEqual([f["task"] for f in by_task["missing"]], ["5.1"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip().splitlines(), ["added: Task 5.1: omi-board/tests/test_c.py"])
        self.assertIn(f"- Test: `omi-board/tests/test_c.py` (uses {ITEMS})", fixed)
        self.assertEqual(code_task, 1)
        self.assertIn("--task '5.1.2' must be N or N.M", err_task)
        for value, (code_bad, err_bad) in {
            "5.1-5.2": (code_tasks, err_tasks),
            "5.1.2": (code_tasks_312, err_tasks_312),
            "5.0": (code_tasks_50, err_tasks_50),
        }.items():
            with self.subTest(tasks=value):
                self.assertEqual(code_bad, 1)
                self.assertIn(f"--tasks '{value}' must be N, N.M or N-M", err_bad)

    def test_fix_writes_the_plan_and_prints_the_added_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text(PLAN, encoding="utf-8")
            code, out, _ = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r", "--fix")
            fixed = plan_file.read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines(),
                         [f"added: Task 1: omi-board/tests/test_c.py"])
        self.assertEqual(fixed,
                         PLAN.replace("- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n",
                                      "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n"
                                      f"- Test: `omi-board/tests/test_c.py` (uses {ITEMS})\n"))

    def test_fix_with_tasks_range_skips_other_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text(PLAN, encoding="utf-8")
            code, out, _ = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                   "--fix", "--tasks", "2-3")
            fixed = plan_file.read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines(), ["(nothing added)"])
        self.assertEqual(fixed, PLAN)

    def test_fix_default_skips_done_and_cancelled_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text(PLAN, encoding="utf-8")
            run_cli_json(root, "import-plan", "docs/plans/p.md", "--repo", "r")
            # OMI-2 is Task 1 of the plan.
            self.assertEqual(run_cli(root, "move", "OMI-2", "--status", "done")[0], 0)
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r", "--fix")
            fixed = plan_file.read_text(encoding="utf-8")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip().splitlines(), ["(nothing added)"])
        self.assertEqual(fixed, PLAN)

    def test_caller_finding_prints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            repo = _repo(root)
            (repo / "omi-board/scripts/omi_board/items.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            (repo / "omi-board/scripts/omi_board/caller.py").write_text(
                "from omi_board.items import f\nf()\n", encoding="utf-8")
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(
                PLAN.replace(f"- Modify: `{ITEMS}`", f"- Modify: `{ITEMS}` (change `f`)"), encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r")
            parsed = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
        caller_line = (f"Task 1: omi-board/scripts/omi_board/caller.py calls f from {ITEMS}:"
                       " add it to Files or mark it Unaffected")
        self.assertEqual(code, 0, err)
        self.assertIn(caller_line, out.splitlines())
        self.assertIn(caller_line, [f["line"] for f in parsed["missing"]])

    def test_own_folder_line_is_printed_and_exit_code_stays_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (root / "shop").mkdir()
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `shop/web/a.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "shop")
            parsed = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "shop")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "Task 1: shop/web/a.ts starts with the repo's own folder: write web/a.ts")
        self.assertEqual([f["line"] for f in parsed["missing"]], [out.strip()])

    def test_own_folder_at_the_workspace_root_repo_stays(self):
        # `--repo .` in a workspace folder `shop`: the repo is the workspace itself, its name still counts.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(Path(tmp) / "shop")
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `shop/web/a.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", ".")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "Task 1: shop/web/a.ts starts with the repo's own folder: write web/a.ts")

    def test_own_folder_of_a_nested_repo_refuses_the_workspace_paths(self):
        # `--repo sandbox/shop`: a plan that writes paths from the workspace root, prefixed by the repo's
        # own path, is refused once per path.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (root / "sandbox" / "shop").mkdir(parents=True)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `sandbox/shop/web/a.ts`\n\n"
                                 "### Task 2: B\n\n**Files:**\n"
                                 "- Modify: `sandbox/shop/web/b.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "sandbox/shop")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip().splitlines(), [
            "Task 1: sandbox/shop/web/a.ts starts with the repo's own folder: write web/a.ts",
            "Task 2: sandbox/shop/web/b.ts starts with the repo's own folder: write web/b.ts"])

    def test_own_folder_of_a_nested_repo_refuses_the_prefixed_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (root / "sandbox" / "shop").mkdir(parents=True)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `shop/web/a.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "sandbox/shop")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "Task 1: shop/web/a.ts starts with the repo's own folder: write web/a.ts")

    def test_own_folder_of_a_nested_repo_leaves_the_repo_paths_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (root / "sandbox" / "shop").mkdir(parents=True)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `web/a.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "sandbox/shop")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "(no missing tests)")

    def test_own_folder_of_a_repo_that_holds_the_first_part_accepts_the_path(self):
        # Catches: the folder question asking for the whole stripped prefix, so a repo that really holds
        # the written path's first part (`sandbox/`, no `sandbox/shop/`) is still refused.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (root / "sandbox" / "shop" / "sandbox").mkdir(parents=True)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            plan_file.write_text("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                                 "- Create: `sandbox/shop/web/a.ts`\n", encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "sandbox/shop")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "(no missing tests)")

    def test_cli_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
            out = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
        self.assertEqual(out, {"missing": [{"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS,
                                               "line": line({"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS})}],
                               "warnings": []})


def _big_plan():
    sources = "".join(f"- Create: `pkg/f{i}.py`\n" for i in range(4))
    rules = "\n".join(f"- `f{i}()`" for i in range(13))
    return (PLAN.replace("- Create: `omi-board/scripts/omi_board/new.py`\n", sources)
            + f"\n**Interfaces:**\n{rules}\n")


BIG_WARNING = ("Task 1: 5 source files (limit 4), 13 rules (limit 12):"
               " split it, or add '**Size:** <reason>'")


class SizeWarnings(unittest.TestCase):
    def test_text_and_json_print_the_warning_after_the_missing_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(_big_plan(), encoding="utf-8")
            code, out, err = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r")
            parsed = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
        self.assertEqual(code, 0, err)
        missing = line({"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS})
        self.assertEqual(out.strip().splitlines(), [missing, f"warning: {BIG_WARNING}"])
        self.assertEqual(parsed["warnings"], [BIG_WARNING])
        self.assertEqual([f["line"] for f in parsed["missing"]], [missing])

    def test_task_and_tasks_limit_the_warnings_and_fix_prints_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            plan_file = root / "docs/plans/p.md"
            second = "\n### Task 2: B\n\n**Files:**\n- Create: `pkg/other.py`\n\n**Interfaces:**\n- `b()`\n"
            plan_file.write_text(_big_plan() + second, encoding="utf-8")
            first_json = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r", "--task", "1")
            second_json = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r", "--task", "2")
            code1, out1, _ = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                     "--fix", "--tasks", "1")
            code2, out2, _ = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r",
                                     "--fix", "--tasks", "2")
            code3, out3, _ = run_cli(root, "files-check", "docs/plans/p.md", "--repo", "r", "--fix")
        self.assertEqual(first_json["warnings"], [BIG_WARNING])
        self.assertEqual(second_json["warnings"], [])
        self.assertEqual(code1, 0)
        self.assertIn(f"warning: {BIG_WARNING}", out1.splitlines())
        self.assertEqual(code2, 0)
        self.assertNotIn("warning:", out2)
        self.assertEqual(code3, 0)
        self.assertIn(f"warning: {BIG_WARNING}", out3.splitlines())


if __name__ == "__main__":
    unittest.main()
