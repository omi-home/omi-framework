"""write_lint_task: `runs/<KEY>/lint.json` and the files the task's findings excuse."""
import json
import unittest
from pathlib import PurePosixPath

from fake_ports import FakeBoard, FakeFiles, FakeRepos, FakeState, fake_ports
from omi_squad.agents.use_cases.write_lint_task import write_lint_task
from omi_squad.shared.domain.squad import Squad

SQ = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3, gate_slots=1, profiles={},
           apps=[{"path": "sandbox/api", "verify": ["go test ./..."]}, {"path": "web", "verify": ["npm test"]}],
           label="x")


def planned(file, by="OMI-2", key="F-1"):
    return {"key": key, "status": "planned", "fixed_by": by, "file": file}


class WriteLintTask(unittest.TestCase):
    def setUp(self):
        self.state = FakeState()

    def _write(self, *findings):
        files = FakeFiles()
        board = FakeBoard(findings=findings)
        write_lint_task(fake_ports(board=board, files=files, state=self.state,
                                   repos=FakeRepos(by_app={"web": "web"})), SQ, "OMI-2")
        self.assertIn(("finding", "list", ("--item", "OMI-2", "--status", "planned")), board.calls)
        return json.loads(files.read("OMI-2", "lint.json"))

    def test_writes_the_task_with_the_repo_of_each_app(self):
        # Catches: lint.json written without the workspace's repo lookup, so other repos' commands count.
        task = self._write()
        self.assertEqual((task["repo"], task["excused"]), ("sandbox/api", []))
        self.assertEqual(task["test_commands"], [{"app": "", "command": "go test ./..."}])
        self.assertEqual(self.state.saved, [])   # nothing excused: the state is not rewritten

    def test_two_findings_on_one_file_name_it_once(self):
        # Catches: two findings on one file naming it twice.
        self.assertEqual(self._write(planned("a.go"), planned("a.go", key="F-2"))["excused"], ["a.go"])

    def test_finding_for_another_item_does_not_excuse(self):
        # Catches: any planned finding's file excusing a loss, without fixed_by this task.
        self.assertEqual(self._write(planned("a.go", by="OMI-9"))["excused"], [])

    def test_saved_file_stays_excused_once_its_finding_is_gone(self):
        # Catches: collect dismissing the fixed finding (or fix_round releasing it at max_attempts), then the
        # next gate refusing the loss the finding asked for.
        self._write(planned("a.go"))
        self.assertEqual(self._write()["excused"], ["a.go"])
        self.assertEqual(len(self.state.saved), 1)   # unchanged the second time: saved once

    def test_later_finding_on_b_go_joins_saved_a_go_in_order(self):
        # Catches: union losing order or duplicates, or a later planned finding replacing the saved list.
        self._write(planned("a.go"))
        self.assertEqual(self._write(planned("b.go", key="F-2"), planned("a.go"))["excused"], ["a.go", "b.go"])
        self.assertEqual(self.state.load("OMI-2")["excused_files"], ["a.go", "b.go"])


if __name__ == "__main__":
    unittest.main()
