"""omi_board.files_check: tests that use a modified module but are missing from a task's Files."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_root, run_cli_json
from omi_board import files_check
from omi_board.plan_import import parse_plan

ITEMS = "omi-board/scripts/omi_board/items.py"
PLAN = """# P Plan

### Task 1: A

**Files:**
- Modify: `omi-board/scripts/omi_board/items.py`
- Create: `omi-board/scripts/omi_board/new.py`
- Test: `omi-board/tests/test_a.py`
- Unaffected: `omi-board/tests/test_b.py` (fixtures only)
"""


def _repo(tmp):
    repo = Path(tmp) / "r"
    for rel, text in {"omi-board/tests/test_a.py": "from omi_board import items\n",
                      "omi-board/tests/test_b.py": "from omi_board import items\n",
                      "omi-board/tests/test_c.py": "from omi_board.items import x\n",
                      "omi-board/scripts/omi_board/items.py": "",
                      "omi-board/scripts/omi_board.py": ""}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    return repo


def _plan_with_step(step):
    return PLAN + f"\n- [ ] Step 4: Run\n\nRun: `{step}`\nExpected: PASS\n"


class Uses(unittest.TestCase):
    def test_python_from_package_import(self):
        t = "omi-board/tests/test_a.py"
        self.assertTrue(files_check.uses(t, "from omi_board import items, quota\n", "omi-board/scripts/omi_board/quota.py"))
        self.assertFalse(files_check.uses(t, "from omi_board import itemsx\n", ITEMS))

    def test_python_parenthesised_and_dotted(self):
        t = "omi-board/tests/test_a.py"
        self.assertTrue(files_check.uses(t, "from omi_board import (\n    store,\n    items,\n)\n", ITEMS))
        self.assertTrue(files_check.uses(t, "from omi_board.items import effective_level\n", ITEMS))

    def test_js_import(self):
        self.assertTrue(files_check.uses("omi-board/tests/web/a.mjs",
                                         'import { a } from "../../scripts/omi_board/web/settings.js";',
                                         "omi-board/scripts/omi_board/web/settings.js"))

    def test_entry_script_same_plugin_only(self):
        text, script = 'SCRIPT = "omi_board.py"', "omi-board/scripts/omi_board.py"
        self.assertTrue(files_check.uses("omi-board/tests/helpers.py", text, script))
        self.assertFalse(files_check.uses("omi-squad/tests/helpers.py", text, script))

    def test_root_scripts_entry_matches_any_test(self):
        self.assertTrue(files_check.uses("tests/test_run.py", 'RUN = "run.py"', "scripts/run.py"))


class RunSteps(unittest.TestCase):
    def test_bold_step_with_run_line(self):
        self.assertEqual(files_check._run_steps("- [ ] **Step 2: Run test to verify it fails**\n\n"
                                                 "Run: `python3 -m pytest -q omi-squad/tests`"),
                         [("2", "python3 -m pytest -q omi-squad/tests")])

    def test_command_on_the_step_line(self):
        self.assertEqual(files_check._run_steps("- [ ] **Step 4: Run** `cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py`. Expected: PASS."),
                         [("4", "cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py")])

    def test_plain_step_with_run_line(self):
        self.assertEqual(files_check._run_steps("- [ ] Step 2: Run\n\nRun: `pytest -q x.py`"),
                         [("2", "pytest -q x.py")])


class Check(unittest.TestCase):
    def test_check_reports_missing_and_respects_files_and_unaffected(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(parse_plan(PLAN), _repo(tmp))
        self.assertEqual([{k: f[k] for k in ("task", "test", "module")} for f in found],
                         [{"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS}])
        self.assertEqual(files_check.line(found[0]), "Task 1: omi-board/tests/test_c.py uses "
                         f"{ITEMS}: add it to Files or mark it Unaffected")

    def test_tests_in_hidden_venv_and_node_modules_are_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(tmp)
            for rel in (".venv/lib/x/tests/test_v.py", "node_modules/y/tests/test_n.py"):
                (repo / rel).parent.mkdir(parents=True)
                (repo / rel).write_text("from omi_board import items\n", encoding="utf-8")
            found = files_check.check(parse_plan(PLAN), repo)
        self.assertEqual([f["test"] for f in found], ["omi-board/tests/test_c.py"])

    def test_create_paths_are_not_checked(self):
        plan = parse_plan(PLAN.replace("- Modify:", "- Create:"))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(files_check.check(plan, _repo(tmp)), [])

    def test_missing_repo_dir_gives_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(files_check.check(parse_plan(PLAN), Path(tmp) / "nope"), [])

    def test_src_layout(self):
        t = "tests/test_models.py"
        self.assertTrue(files_check.uses(t, "from app import models\n", "src/app/models.py"))
        self.assertTrue(files_check.uses(t, "from app.models import X\n", "app/models.py"))
        self.assertTrue(files_check.uses(t, "import app.sub.x\n", "app/sub/x.py"))

    def test_skips_build_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(tmp)
            for rel in ("build/tests/test_b.py", "dist/tests/test_d.py", "target/tests/test_t.py"):
                (repo / rel).parent.mkdir(parents=True)
                (repo / rel).write_text("from omi_board import items\n", encoding="utf-8")
            found = files_check.check(parse_plan(PLAN), repo)
        self.assertEqual([f["test"] for f in found], ["omi-board/tests/test_c.py"])

    def test_finding_has_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(parse_plan(PLAN), _repo(tmp))
        self.assertEqual([f["line"] for f in found], [files_check.line(f) for f in found])
        self.assertTrue(found)

    def test_folder_step_reports_the_folder(self):
        plan = parse_plan(_plan_with_step("python3 -m pytest -q omi-squad/tests"))
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        self.assertEqual(len(folder), 1)
        self.assertEqual(folder[0]["folder"], "omi-squad/tests")
        self.assertEqual(folder[0]["task"], 1)
        self.assertIn("line", folder[0])
        self.assertEqual(files_check.line(folder[0]),
                         "Task 1: Step 4 runs the whole folder omi-squad/tests:"
                         " run only the task's test files (the gate runs the suites)")

    def test_test_file_step_gives_no_folder_finding(self):
        plan = parse_plan(_plan_with_step("python3 -m pytest -q omi-squad/tests/test_hub.py"))
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(plan, _repo(tmp))
        self.assertEqual([f for f in found if "folder" in f], [])

    def test_discover_folder_with_pattern_gives_none(self):
        plan = parse_plan(_plan_with_step("python3 -m unittest discover -s omi-squad/tests -p test_hub.py"))
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(plan, _repo(tmp))
        self.assertEqual([f for f in found if "folder" in f], [])

    def test_discover_folder_without_pattern_reports_it(self):
        plan = parse_plan(_plan_with_step("python3 -m unittest discover -s omi-squad/tests"))
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        self.assertEqual([f["folder"] for f in folder], ["omi-squad/tests"])

    def test_serial_pytest_file_step_reports_serial(self):
        for command in ("python3 -m pytest -q omi-squad/tests/test_pipeline.py",
                        "pytest -q omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = files_check.check(plan, _repo(tmp))
                serial = [f for f in found if f.get("serial")]
                self.assertEqual(len(serial), 1)
                self.assertEqual(serial[0]["task"], 1)
                self.assertEqual(serial[0]["step"], "4")
                self.assertEqual(files_check.line(serial[0]),
                                 "Task 1: Step 4 runs test files serially:"
                                 " add -n 10 --dist worksteal, or name test ids")

    def test_pytest_file_step_with_parallel_or_test_id_gives_no_serial_finding(self):
        for command in ("python3 -m pytest -q -n 10 --dist worksteal omi-squad/tests/test_pipeline.py",
                        "python3 -m pytest -q omi-squad/tests/test_pipeline.py::Pipeline::test_x",
                        "python3 -m pytest -q -k name omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = files_check.check(plan, _repo(tmp))
                self.assertEqual([f for f in found if f.get("serial")], [])

    def test_non_pytest_file_step_gives_no_serial_finding(self):
        for command in ("python3 -m unittest omi-squad.tests.test_pipeline",
                        "npm test -- omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = files_check.check(plan, _repo(tmp))
                self.assertEqual([f for f in found if f.get("serial")], [])

    def test_bold_steps_report_folder_and_serial(self):
        plan_text = PLAN + ("\n- [ ] **Step 2: Run test to verify it fails**\n\n"
                            "Run: `python3 -m pytest -q omi-squad/tests`\nExpected: FAIL\n"
                            "- [ ] **Step 4: Run** `cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py`. Expected: PASS.\n")
        plan = parse_plan(plan_text)
        with tempfile.TemporaryDirectory() as tmp:
            found = files_check.check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        serial = [f for f in found if f.get("serial")]
        self.assertEqual([(f["step"], f["folder"]) for f in folder], [("2", "omi-squad/tests")])
        self.assertEqual([f["step"] for f in serial], ["4"])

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

    def test_cli_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
            out = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
        self.assertEqual(out, {"missing": [{"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS,
                                              "line": files_check.line({"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS})}]})


if __name__ == "__main__":
    unittest.main()
