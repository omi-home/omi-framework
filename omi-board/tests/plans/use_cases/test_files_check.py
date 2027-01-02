"""plans.use_cases.files_check: tests that use a modified module but are missing from a task's Files."""
import tempfile
import unittest
from pathlib import Path

from helpers import CHECK_MODULE as ITEMS, CHECK_PLAN as PLAN, make_check_repo as _repo
from omi_board.entry.wiring import plans_ports
from omi_board.plans.domain.plan_parser import parse_plan
from omi_board.plans.domain.run_steps import line
from omi_board.plans.use_cases.files_check import check


def _check(plan, repo_dir):
    return check(plans_ports(None, Path(repo_dir).parent, repo_dir), plan)


def _plan_with_step(step):
    return PLAN + f"\n- [ ] Step 4: Run\n\nRun: `{step}`\nExpected: PASS\n"


class Check(unittest.TestCase):
    def test_check_reports_missing_and_respects_files_and_unaffected(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(parse_plan(PLAN), _repo(tmp))
        self.assertEqual([{k: f[k] for k in ("task", "test", "module")} for f in found],
                         [{"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS}])
        self.assertEqual(line(found[0]), "Task 1: omi-board/tests/test_c.py uses "
                         f"{ITEMS}: add it to Files or mark it Unaffected")

    def test_tests_in_hidden_venv_and_node_modules_are_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(tmp)
            for rel in (".venv/lib/x/tests/test_v.py", "node_modules/y/tests/test_n.py"):
                (repo / rel).parent.mkdir(parents=True)
                (repo / rel).write_text("from omi_board import items\n", encoding="utf-8")
            found = _check(parse_plan(PLAN), repo)
        self.assertEqual([f["test"] for f in found], ["omi-board/tests/test_c.py"])

    def test_create_paths_are_not_checked(self):
        plan = parse_plan(PLAN.replace("- Modify:", "- Create:"))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_check(plan, _repo(tmp)), [])

    def test_missing_repo_dir_gives_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_check(parse_plan(PLAN), Path(tmp) / "nope"), [])

    def test_skips_build_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(tmp)
            for rel in ("build/tests/test_b.py", "dist/tests/test_d.py", "target/tests/test_t.py"):
                (repo / rel).parent.mkdir(parents=True)
                (repo / rel).write_text("from omi_board import items\n", encoding="utf-8")
            found = _check(parse_plan(PLAN), repo)
        self.assertEqual([f["test"] for f in found], ["omi-board/tests/test_c.py"])

    def test_finding_has_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(parse_plan(PLAN), _repo(tmp))
        self.assertEqual([f["line"] for f in found], [line(f) for f in found])
        self.assertTrue(found)

    def test_folder_step_reports_the_folder(self):
        plan = parse_plan(_plan_with_step("python3 -m pytest -q omi-squad/tests"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        self.assertEqual(len(folder), 1)
        self.assertEqual(folder[0]["folder"], "omi-squad/tests")
        self.assertEqual(folder[0]["task"], 1)
        self.assertIn("line", folder[0])
        self.assertEqual(line(folder[0]),
                         "Task 1: Step 4 runs the whole folder omi-squad/tests:"
                         " run only the task's test files (the gate runs the suites)")

    def test_test_file_step_gives_no_folder_finding(self):
        plan = parse_plan(_plan_with_step("python3 -m pytest -q omi-squad/tests/test_hub.py"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        self.assertEqual([f for f in found if "folder" in f], [])

    def test_discover_folder_with_pattern_gives_none(self):
        plan = parse_plan(_plan_with_step("python3 -m unittest discover -s omi-squad/tests -p test_hub.py"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        self.assertEqual([f for f in found if "folder" in f], [])

    def test_discover_folder_without_pattern_reports_it(self):
        plan = parse_plan(_plan_with_step("python3 -m unittest discover -s omi-squad/tests"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        self.assertEqual([f["folder"] for f in folder], ["omi-squad/tests"])

    def test_serial_pytest_file_step_reports_serial(self):
        for command in ("python3 -m pytest -q omi-squad/tests/test_pipeline.py",
                        "pytest -q omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = _check(plan, _repo(tmp))
                serial = [f for f in found if f.get("serial")]
                self.assertEqual(len(serial), 1)
                self.assertEqual(serial[0]["task"], 1)
                self.assertEqual(serial[0]["step"], "4")
                self.assertEqual(line(serial[0]),
                                 "Task 1: Step 4 runs test files serially:"
                                 " add -n 10 --dist worksteal, or name test ids")

    def test_pytest_file_step_with_parallel_or_test_id_gives_no_serial_finding(self):
        for command in ("python3 -m pytest -q -n 10 --dist worksteal omi-squad/tests/test_pipeline.py",
                        "python3 -m pytest -q omi-squad/tests/test_pipeline.py::Pipeline::test_x",
                        "python3 -m pytest -q -k name omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = _check(plan, _repo(tmp))
                self.assertEqual([f for f in found if f.get("serial")], [])

    def test_non_pytest_file_step_gives_no_serial_finding(self):
        for command in ("python3 -m unittest omi-squad.tests.test_pipeline",
                        "npm test -- omi-squad/tests/test_pipeline.py"):
            with self.subTest(command=command):
                plan = parse_plan(_plan_with_step(command))
                with tempfile.TemporaryDirectory() as tmp:
                    found = _check(plan, _repo(tmp))
                self.assertEqual([f for f in found if f.get("serial")], [])

    def test_a_group_is_not_checked(self):
        plan = parse_plan(
            "# P Plan\n\n### Task 5: A group\n\n**Files:**\n"
            f"- Modify: `{ITEMS}`\n"
            "- Test: `omi-board/tests/test_a.py`\n"
            "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n\n"
            "- [ ] **Step 1: Run** `omi-board/tests/test_c.py`.\n\n"
            "### Task 5.1: A part\n\n**Files:**\n"
            f"- Modify: `{ITEMS}`\n"
            "- Test: `omi-board/tests/test_a.py`, `omi-board/tests/test_c.py`\n"
            "- Unaffected: `omi-board/tests/test_b.py` (fixtures only)\n")
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        self.assertEqual(found, [])

    def test_findings_of_tasks_and_sub_tasks_sort(self):
        from types import SimpleNamespace
        tasks = [{"number": n, "files": [("modify", f"pkg/missing_{n}.py")], "body": ""}
                 for n in (6, "5.10", 5, "5.2")]
        found = check(SimpleNamespace(files=_Files({})), {"tasks": tasks})
        self.assertEqual([f["task"] for f in found], [5, "5.2", "5.10", 6])

    def test_step_file_not_in_files_is_reported(self):
        # repo root is the temp dir, so the step path exists under it when known reads via the repo
        plan_text = (PLAN + "\n- [ ] **Step 2: Run** extend `MIGRATED` in "
                     "`omi-board/tests/test_c.py`.\n")
        plan = parse_plan(plan_text)
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        step_file = [f for f in found if f.get("kind") == "step-file"]
        self.assertEqual([(f["task"], f["path"]) for f in step_file],
                         [(1, "omi-board/tests/test_c.py")])
        self.assertEqual(line(step_file[0]),
                         "Task 1: step names omi-board/tests/test_c.py, which is not in its Files:"
                         " add it (Modify or Test) or reword the step")

    def test_step_file_listed_in_files_gives_none(self):
        plan_text = (PLAN + "\n- [ ] **Step 2: Run** extend `omi-board/tests/test_a.py`.\n")
        plan = parse_plan(plan_text)
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        self.assertEqual([f for f in found if f.get("kind") == "step-file"], [])

    def test_bold_steps_report_folder_and_serial(self):
        plan_text = PLAN + ("\n- [ ] **Step 2: Run test to verify it fails**\n\n"
                            "Run: `python3 -m pytest -q omi-squad/tests`\nExpected: FAIL\n"
                            "- [ ] **Step 4: Run** `cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py`. Expected: PASS.\n")
        plan = parse_plan(plan_text)
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        folder = [f for f in found if "folder" in f]
        serial = [f for f in found if f.get("serial")]
        self.assertEqual([(f["step"], f["folder"]) for f in folder], [("2", "omi-squad/tests")])
        self.assertEqual([f["step"] for f in serial], ["4"])
    def test_real_e2e_cli_reaching_quota_adapter_is_reported(self):
        checkout = Path(__file__).resolve().parents[4]
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/quota/adapters/sqlite_quota.py`\n")
        found = _check(plan, checkout)
        profile = [f for f in found if f.get("test") == "omi-board/tests/e2e/profiles/test_profile_cli.py"]
        self.assertTrue(profile)

    def test_real_e2e_cli_not_reaching_document_module_is_not_reported(self):
        checkout = Path(__file__).resolve().parents[4]
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/documents/domain/doc_paths.py`\n")
        found = _check(plan, checkout)
        self.assertFalse(any(f.get("test") == "omi-board/tests/e2e/profiles/test_profile_cli.py" for f in found))
    def test_e2e_reachability_is_cached_per_test_and_package(self):
        checkout = Path(__file__).resolve().parents[4]
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Modify: `omi-board/tests/helpers.py`\n\n"
                          "### Task 2: B\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/quota/adapters/sqlite_quota.py`\n")
        found = _check(plan, checkout)
        self.assertTrue(any(f["task"] == 2 and f.get("test") ==
                            "omi-board/tests/e2e/profiles/test_profile_cli.py" for f in found))

    def test_real_e2e_milestone_cli_reaches_milestone_adapter(self):
        checkout = Path(__file__).resolve().parents[4]
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/milestones/adapters/sqlite_milestones.py`\n")
        found = _check(plan, checkout)
        self.assertTrue(any(f.get("test") == "omi-board/tests/e2e/items/test_relations_cli.py" for f in found))


class ImporterAndPath(unittest.TestCase):
    def _repo_with(self, tmp, extra):
        repo = _repo(tmp)
        for rel, text in extra.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return repo

    def test_importer_of_a_deleted_module_is_listed(self):
        plan = parse_plan(PLAN.replace(
            "- Modify:", "- Modify: `omi-board/scripts/omi_board/items.py` (delete it)\n- Modify:"))
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {"omi-board/scripts/omi_board/use_x.py": "from omi_board.items import x\n",
                                          "omi-board/tests/test_i.py": "from omi_board.items import x\n"})
            found = _check(plan, repo)
        imp = [f for f in found if f.get("kind") == "importer"]
        self.assertEqual([(f["task"], f["path"], f["module"]) for f in imp],
                         [(1, "omi-board/scripts/omi_board/use_x.py", ITEMS)])
        self.assertEqual(line(imp[0]),
                         f"Task 1: {imp[0]['path']} imports {ITEMS}, which this task deletes:"
                         " add it to Files or mark it Unaffected")

    def test_name_moved_out_of_a_modified_module_importer_is_listed(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/items.py` (move `thing` out of it)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {"omi-board/scripts/omi_board/use_x.py": "from omi_board.items import thing\n"})
            found = _check(plan, repo)
        imp = [f for f in found if f.get("kind") == "importer"]
        self.assertEqual([(f["task"], f["path"], f.get("name")) for f in imp],
                         [(1, "omi-board/scripts/omi_board/use_x.py", "thing")])

    def test_missing_modify_path_is_an_error(self):
        plan = parse_plan(PLAN.replace(ITEMS, "omi-board/scripts/omi_board/nope.py"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        path = [f for f in found if f.get("kind") == "path"]
        self.assertEqual([(f["task"], f["path"]) for f in path],
                         [(1, "omi-board/scripts/omi_board/nope.py")])
        self.assertEqual(line(path[0]),
                         "Task 1: omi-board/scripts/omi_board/nope.py is not a file in the repo"
                         " and no earlier task creates it")

    def test_existing_go_mod_modify_path_is_no_error(self):
        # A repo-root file with an unlisted extension exists, so it is a file path, not a dotted symbol.
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n- Modify: `go.mod`\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {"go.mod": "module x\n"})
            found = _check(plan, repo)
        self.assertEqual([f for f in found if f.get("kind") == "path"], [])

    def test_missing_bare_modify_path_is_an_error(self):
        # A bare name (`extra.go`, `ports.py`) must exist too: it is the Task 7/13 fake-Modify shape.
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n- Modify: `ports.py`\n")
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        path = [f for f in found if f.get("kind") == "path"]
        self.assertEqual([(f["task"], f["path"]) for f in path], [(1, "ports.py")])

    def test_remove_the_helper_is_not_a_delete_of_the_module(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          f"- Modify: `{ITEMS}` (remove the unused helper)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {"omi-board/scripts/omi_board/use_x.py": "from omi_board.items import x\n"})
            found = _check(plan, repo)
        self.assertEqual([f for f in found if f.get("kind") == "importer"], [])

    def test_name_after_the_move_word_only_is_a_moved_importer(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          f"- Modify: `{ITEMS}` (move `thing` to `new.py`; `helper` stays)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {"omi-board/scripts/omi_board/use_x.py": "from omi_board.items import helper\n"})
            found = _check(plan, repo)
        self.assertEqual([f for f in found if f.get("kind") == "importer"], [])

    def test_modify_path_created_by_an_earlier_task_is_known(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Create: `omi-board/scripts/omi_board/newmod.py`\n\n"
                          "### Task 2: B\n\n**Files:**\n"
                          "- Modify: `omi-board/scripts/omi_board/newmod.py`\n")
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        self.assertEqual([f for f in found if f.get("kind") == "path"], [])

    def test_dotted_symbol_modify_line_is_an_error(self):
        plan = parse_plan(PLAN.replace(ITEMS, "omi_board.items"))
        with tempfile.TemporaryDirectory() as tmp:
            found = _check(plan, _repo(tmp))
        path = [f for f in found if f.get("kind") == "path"]
        self.assertEqual([(f["task"], f["path"]) for f in path], [(1, "omi_board.items")])


class CallerOfChangedFunction(unittest.TestCase):
    A = "pkg/a.py"

    def _repo_with(self, tmp, extra):
        repo = _repo(tmp)
        for rel, text in extra.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return repo

    def _plan(self, files):
        return parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n" + files)

    def test_caller_of_a_changed_function_is_named(self):
        plan = self._plan(f"- Modify: `{self.A}` (change what `f(...)` returns)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                self.A: "def f():\n    return 1\n",
                "pkg/b.py": "from pkg.a import f\nf()\n",
                "pkg/tests/test_u.py": "from pkg.a import f\nf()\n",
            })
            found = _check(plan, repo)
        callers = [f for f in found if f.get("kind") == "caller"]
        self.assertEqual([(f["task"], f["path"], f.get("name"), f.get("module")) for f in callers],
                         [(1, "pkg/b.py", "f", self.A)])
        self.assertEqual(callers[0]["line"],
                         f"Task 1: pkg/b.py calls f from {self.A}: add it to Files or mark it Unaffected")

    def test_caller_in_files_or_unaffected_gives_none(self):
        repo_extra = {self.A: "def f():\n    return 1\n",
                      "pkg/b.py": "from pkg.a import f\nf()\n"}
        for files in (f"- Modify: `{self.A}` (change `f`)\n- Modify: `pkg/b.py`\n",
                      f"- Modify: `{self.A}` (change `f`)\n- Unaffected: `pkg/b.py` (only reads it)\n"):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                found = _check(self._plan(files), self._repo_with(tmp, repo_extra))
            self.assertEqual([f for f in found if f.get("kind") == "caller"], [])

    def test_backticked_word_not_defined_in_the_file_gives_none(self):
        plan = self._plan(f"- Modify: `{self.A}` (change `nope`)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                self.A: "def f():\n    return 1\n",
                "pkg/b.py": "from pkg.a import nope\nnope()\n",
            })
            found = _check(plan, repo)
        self.assertEqual([f for f in found if f.get("kind") == "caller"], [])

    def test_js_modify_is_skipped(self):
        plan = self._plan("- Modify: `pkg/a.js` (change `f`)\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                "pkg/a.js": "export function f() {}\n",
                "pkg/b.js": "import { f } from './a.js'\nf()\n",
            })
            found = _check(plan, repo)
        self.assertEqual([f for f in found if f.get("kind") == "caller"], [])


class Registrar(unittest.TestCase):
    COMMANDS = "omi-board/scripts/omi_board/item_commands.py"
    MAIN = "omi-board/scripts/omi_board/main.py"
    TEST_MAIN = "omi-board/tests/test_main.py"

    def _repo_with(self, tmp, extra):
        repo = _repo(tmp)
        for rel, text in extra.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return repo

    def _plan(self, files):
        return parse_plan(f"# P Plan\n\n### Task 1: A\n\n**Files:**\n{files}")

    def test_test_of_the_registrar_is_reported(self):
        for call in ("item_commands.register(sub)", "item_commands.register_milestone(sub)"):
            with self.subTest(call=call), tempfile.TemporaryDirectory() as tmp:
                repo = self._repo_with(tmp, {
                    self.COMMANDS: "",
                    self.MAIN: f"from omi_board import item_commands\n{call}\n",
                    self.TEST_MAIN: "from omi_board import main\n",
                })
                found = _check(self._plan(f"- Modify: `{self.COMMANDS}`\n"), repo)
            self.assertEqual([{k: f[k] for k in ("task", "test", "module")} for f in found],
                             [{"task": 1, "test": self.TEST_MAIN, "module": self.COMMANDS}])

    def test_importer_without_a_register_call_gives_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                self.COMMANDS: "",
                self.MAIN: "from omi_board import item_commands\nitem_commands.run(sub)\n",
                self.TEST_MAIN: "from omi_board import main\n",
            })
            found = _check(self._plan(f"- Modify: `{self.COMMANDS}`\n"), repo)
        self.assertEqual([f for f in found if f.get("test") == self.TEST_MAIN], [])

    def test_test_in_files_or_unaffected_gives_nothing(self):
        for files in (f"- Modify: `{self.COMMANDS}`\n- Test: `{self.TEST_MAIN}`\n",
                      f"- Modify: `{self.COMMANDS}`\n- Unaffected: `{self.TEST_MAIN}` (reads it)\n"):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                repo = self._repo_with(tmp, {
                    self.COMMANDS: "",
                    self.MAIN: "from omi_board import item_commands\nitem_commands.register(sub)\n",
                    self.TEST_MAIN: "from omi_board import main\n",
                })
                found = _check(self._plan(files), repo)
            self.assertEqual([f for f in found if f.get("test") == self.TEST_MAIN], [])

    def test_a_test_importing_both_modules_is_reported_once(self):
        both = "omi-board/tests/test_both.py"
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                self.COMMANDS: "",
                self.MAIN: "from omi_board import item_commands\nitem_commands.register(sub)\n",
                both: "from omi_board import item_commands\nfrom omi_board import main\n",
            })
            found = _check(self._plan(f"- Modify: `{self.COMMANDS}`\n"), repo)
        self.assertEqual([f["module"] for f in found if f.get("test") == both], [self.COMMANDS])

    def test_a_registrars_own_registrars_are_not_followed(self):
        test_top = "omi-board/tests/test_top.py"
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with(tmp, {
                self.COMMANDS: "",
                self.MAIN: "from omi_board import item_commands\nitem_commands.register(sub)\n",
                "omi-board/scripts/omi_board/top.py": "from omi_board import main\nmain.register(sub)\n",
                test_top: "from omi_board import top\n",
            })
            found = _check(self._plan(f"- Modify: `{self.COMMANDS}`\n"), repo)
        self.assertEqual([f for f in found if f.get("test") == test_top], [])


class _Files:
    def __init__(self, texts, repo="shop", folders=()):
        self.texts, self.reads = texts, {}
        self.repo, self.folders = repo, set(folders)

    def has_repo(self):
        return True

    def repo_name(self):
        return self.repo

    def is_folder(self, path):
        return path in self.folders

    def is_file(self, path):
        return path in self.texts

    def tests(self):
        return [t for t in self.texts if "/tests/" in t]

    def sources(self):
        return [t for t in self.texts if "/scripts/" in t]

    def read(self, path):
        self.reads[path] = self.reads.get(path, 0) + 1
        return self.texts[path]


class OwnFolder(unittest.TestCase):
    EXPECTED = "Task 1: shop/web/a.ts starts with the repo's own folder: write web/a.ts"

    def _check_repo(self, plan, repo):
        return check(plans_ports(None, repo.parent, repo), plan)

    def _plan(self, *lines):
        return parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n" + "".join(lines))

    def test_create_starting_with_repo_own_folder_is_refused_once(self):
        plan = self._plan("- Create: `shop/web/a.ts`\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "shop"
            repo.mkdir()
            found = self._check_repo(plan, repo)
        self.assertEqual([f["line"] for f in found], [self.EXPECTED])
        self.assertEqual([(f["kind"], f["reason"]) for f in found],
                         [("path", "starts with the repo's own folder: write web/a.ts")])

    def test_modify_and_test_starting_with_repo_own_folder_have_one_finding_each(self):
        for action in ("Modify", "Test"):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                plan = self._plan(f"- {action}: `shop/web/a.ts`\n")
                repo = Path(tmp) / "shop"
                repo.mkdir()
                found = self._check_repo(plan, repo)
            self.assertEqual([f["line"] for f in found], [self.EXPECTED])

    def test_repo_with_a_folder_of_its_own_name_accepts_its_paths(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Create: `shop/web/a.ts`\n\n"
                          "### Task 2: B\n\n**Files:**\n"
                          "- Modify: `shop/web/a.ts`\n"
                          "- Test: `shop/web/a.test.ts`\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "shop"
            (repo / "shop").mkdir(parents=True)
            found = self._check_repo(plan, repo)
        self.assertEqual(found, [])

    def test_earlier_create_of_own_folder_package_file_is_still_refused(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Create: `shop/__init__.py`\n\n"
                          "### Task 2: B\n\n**Files:**\n"
                          "- Modify: `shop/__init__.py`\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "shop"
            repo.mkdir()
            found = self._check_repo(plan, repo)
        expected = "starts with the repo's own folder: write __init__.py"
        self.assertEqual([(f["task"], f["kind"], f["reason"]) for f in found],
                         [(1, "path", expected), (2, "path", expected)])
        self.assertEqual([f["line"] for f in found],
                         [f"Task {n}: shop/__init__.py {expected}" for n in (1, 2)])

    def test_path_with_repo_name_in_the_middle_is_not_refused(self):
        plan = parse_plan("# P Plan\n\n### Task 1: A\n\n**Files:**\n"
                          "- Create: `web/shop/a.ts`\n\n"
                          "### Task 2: B\n\n**Files:**\n"
                          "- Modify: `web/shop/a.ts`\n")
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "shop"
            repo.mkdir()
            found = self._check_repo(plan, repo)
        self.assertEqual(found, [])


class E2eReach(unittest.TestCase):
    def _run(self, module):
        from types import SimpleNamespace
        from unittest import mock
        e2e = "omi-board/tests/e2e/x/test_x_cli.py"
        files = _Files({module: "", e2e: "run_cli(root, 'x')\n"})
        plan = parse_plan(f"# P Plan\n\n### Task 1: A\n\n**Files:**\n- Modify: `{module}`\n")
        prepared = SimpleNamespace(reach=lambda command: {module})
        with mock.patch("omi_board.plans.use_cases.files_check.prepare_e2e", lambda *a: prepared), \
                mock.patch("omi_board.plans.use_cases.files_check.e2e_commands", lambda text: [("x",)]):
            found = check(SimpleNamespace(files=files), plan)
        return found, files.reads[e2e]

    def test_module_directly_in_the_package_is_checked_for_e2e_reach(self):
        # Catches: `scripts + 2 < len(parts) - 1` rejecting omi_board/x.py.
        found, reads = self._run("omi-board/scripts/omi_board/x.py")
        self.assertEqual([f["test"] for f in found], ["omi-board/tests/e2e/x/test_x_cli.py"])
        self.assertEqual(reads, 1)

    def test_a_test_that_imports_and_reaches_the_module_is_reported_once(self):
        # Catches: the e2e loop reporting again a test the importer loop already found.
        from types import SimpleNamespace
        from unittest import mock
        module, e2e = "omi-board/scripts/omi_board/x.py", "omi-board/tests/e2e/x/test_x_cli.py"
        files = _Files({module: "", e2e: "from omi_board import x\nrun_cli(root, 'x')\n"})
        plan = parse_plan(f"# P Plan\n\n### Task 1: A\n\n**Files:**\n- Modify: `{module}`\n")
        prepared = SimpleNamespace(reach=lambda command: {module})
        with mock.patch("omi_board.plans.use_cases.files_check.prepare_e2e", lambda *a: prepared), \
                mock.patch("omi_board.plans.use_cases.files_check.e2e_commands", lambda text: [("x",)]):
            found = check(SimpleNamespace(files=files), plan)
        self.assertEqual([f["test"] for f in found], [e2e])


if __name__ == "__main__":
    unittest.main()
