"""plans.domain.run_steps: a task's Run steps and the line of a files-check finding."""
import unittest

from helpers import CHECK_MODULE as ITEMS
from omi_board.plans.domain.run_steps import line, run_steps, runs_serially, runs_whole_folder


class RunSteps(unittest.TestCase):
    def test_bold_step_with_run_line(self):
        self.assertEqual(run_steps("- [ ] **Step 2: Run test to verify it fails**\n\n"
                                    "Run: `python3 -m pytest -q omi-squad/tests`"),
                         [("2", "python3 -m pytest -q omi-squad/tests")])

    def test_command_on_the_step_line(self):
        self.assertEqual(run_steps("- [ ] **Step 4: Run** `cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py`. Expected: PASS."),
                         [("4", "cd omi-framework && python3 -m pytest -q omi-squad/tests/test_a.py")])

    def test_plain_step_with_run_line(self):
        self.assertEqual(run_steps("- [ ] Step 2: Run\n\nRun: `pytest -q x.py`"),
                         [("2", "pytest -q x.py")])


class Commands(unittest.TestCase):
    def test_whole_folder_needs_a_plugin_and_no_pattern(self):
        self.assertEqual(runs_whole_folder("python3 -m pytest -q omi-squad/tests"), "omi-squad/tests")
        self.assertIsNone(runs_whole_folder("python3 -m unittest discover -s omi-squad/tests -p test_hub.py"))
        self.assertIsNone(runs_whole_folder("python3 -m pytest -q omi-squad/tests/test_hub.py"))

    def test_serial_is_a_whole_pytest_file_without_n(self):
        self.assertTrue(runs_serially("pytest -q omi-squad/tests/test_pipeline.py"))
        self.assertFalse(runs_serially("pytest -q -n 10 omi-squad/tests/test_pipeline.py"))
        self.assertFalse(runs_serially("python3 -m unittest omi-squad.tests.test_pipeline"))


class Line(unittest.TestCase):
    def test_path_and_importer_finding_lines(self):
        self.assertEqual(line({"task": 1, "kind": "path", "path": "nope.py"}),
                         "Task 1: nope.py is not a file in the repo and no earlier task creates it")
        self.assertEqual(line({"task": 1, "kind": "path", "path": "pkg.mod",
                               "reason": "is a dotted symbol, not a file path"}),
                         "Task 1: pkg.mod is a dotted symbol, not a file path")
        self.assertEqual(line({"task": 2, "kind": "importer", "path": "pkg/use_x.py",
                               "module": "pkg/board.py", "deleted": True}),
                         "Task 2: pkg/use_x.py imports pkg/board.py, which this task deletes:"
                         " add it to Files or mark it Unaffected")
        self.assertEqual(line({"task": 2, "kind": "importer", "path": "pkg/use_x.py",
                               "module": "pkg/board.py", "name": "thing"}),
                         "Task 2: pkg/use_x.py imports thing from pkg/board.py:"
                         " add it to Files or mark it Unaffected")

    def test_each_finding_kind_has_its_line(self):
        self.assertEqual(line({"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS}),
                         f"Task 1: omi-board/tests/test_c.py uses {ITEMS}: add it to Files or mark it Unaffected")
        self.assertEqual(line({"task": 2, "step": "4", "folder": "omi-squad/tests"}),
                         "Task 2: Step 4 runs the whole folder omi-squad/tests:"
                         " run only the task's test files (the gate runs the suites)")
        self.assertEqual(line({"task": 3, "step": "4", "serial": True}),
                         "Task 3: Step 4 runs test files serially: add -n 10 --dist worksteal, or name test ids")

    def test_caller_line(self):
        self.assertEqual(line({"task": 1, "kind": "caller", "path": "pkg/b.py", "module": "pkg/a.py", "name": "f"}),
                         "Task 1: pkg/b.py calls f from pkg/a.py: add it to Files or mark it Unaffected")

    def test_every_kind_renders(self):
        findings = [
            {"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS},
            {"task": 1, "kind": "path", "path": "nope.py"},
            {"task": 1, "kind": "importer", "path": "pkg/use_x.py", "module": "pkg/a.py", "deleted": True},
            {"task": 1, "kind": "step-file", "path": "pkg/test_a.py"},
            {"task": 1, "kind": "caller", "path": "pkg/b.py", "module": "pkg/a.py", "name": "f"},
            {"task": 1, "step": "4", "serial": True},
            {"task": 1, "step": "4", "folder": "omi-squad/tests"},
        ]
        for finding in findings:
            with self.subTest(finding=finding):
                rendered = line(finding)
                self.assertIsInstance(rendered, str)
                self.assertTrue(rendered)


if __name__ == "__main__":
    unittest.main()
