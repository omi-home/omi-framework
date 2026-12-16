"""plans.domain.step_paths: backticked paths in step lines that a task's Files do not list."""
import unittest

from omi_board.plans.domain.step_paths import unlisted

ARCH = "omi-board/tests/e2e/test_architecture.py"


def _task(body, files=()):
    return {"files": list(files), "unaffected": [], "body": body}


class Unlisted(unittest.TestCase):
    def test_step_path_not_in_files_and_known(self):
        task = _task(f"- [ ] **Step 2: Run** extend `MIGRATED` in `{ARCH}`.")
        self.assertEqual(unlisted(task, lambda path: path == ARCH), [ARCH])

    def test_listed_in_files(self):
        task = _task(f"- [ ] **Step 2: Run** extend `{ARCH}`.", [("modify", ARCH)])
        self.assertEqual(unlisted(task, lambda path: True), [])

    def test_unaffected_in_files(self):
        task = _task(f"- [ ] **Step 2: Run** extend `{ARCH}`.")
        task["unaffected"] = [ARCH]
        self.assertEqual(unlisted(task, lambda path: True), [])

    def test_unknown_workspace_path(self):
        task = _task("- [ ] **Step 2: Run** read `docs/plans/x.md`.")
        self.assertEqual(unlisted(task, lambda path: False), [])

    def test_folder_without_extension(self):
        task = _task("- [ ] **Step 2: Run** `omi-board/tests/items` here.")
        self.assertEqual(unlisted(task, lambda path: True), [])

    def test_once_each_in_order(self):
        task = _task(f"- [ ] **Step 2:** `{ARCH}` again `{ARCH}` and `docs/plans/x.md`.\n"
                     "- [ ] Step 3: see `docs/plans/x.md` too.\n")
        self.assertEqual(unlisted(task, lambda path: True), [ARCH, "docs/plans/x.md"])


if __name__ == "__main__":
    unittest.main()
