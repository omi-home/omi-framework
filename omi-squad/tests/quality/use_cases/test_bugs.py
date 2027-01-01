"""bugs: the title of a failed-criterion bug, and the open ones that block a quality control run."""
import unittest
from types import SimpleNamespace

import helpers  # noqa: F401  puts scripts/ on sys.path

from omi_squad.quality.use_cases.bugs import bug_files, bug_title, open_qc_bugs


def _bug(key, title, status="open", kind="bug"):
    return {"key": key, "kind": kind, "title": title, "status": status}


class BugFiles(unittest.TestCase):
    def _board(self):
        tasks = [{"key": "T-1", "kind": "task", "status": "done", "parent": "F-1",
                  "files": [{"path": "a/path.py", "action": "modify"}]},
                 {"key": "T-2", "kind": "task", "status": "done", "parent": "F-1",
                  "files": [{"path": "omi-skills/x/write_lint.py", "action": "modify"},
                            {"path": "omi-skills/templates/lint/y", "action": "modify"}]}]
        return SimpleNamespace(call=lambda *a, **k: tasks, show=lambda key: {"repo": "r"})

    def test_paths_are_found_inside_the_cell_text(self):
        # Catches: a cell with backticks and explanations matching no task, so the bug gets the union.
        row = {"files": "`omi-skills/x/write_lint.py` (`if stack` skips Go); omi-skills/templates/lint/"}
        self.assertEqual(bug_files(self._board(), "F-1", row)[0]["path"], "omi-skills/x/write_lint.py")

    def test_line_suffix_still_matches(self):
        files = bug_files(self._board(), "F-1", {"files": "a/path.py:169"})
        self.assertEqual([f["path"] for f in files], ["a/path.py"])

    def test_result_does_not_depend_on_the_prefix(self):
        tasks = [{"key": "T-1", "kind": "task", "status": "done", "parent": "F-1",
                  "files": [{"path": "omi-squad/x.py", "action": "modify"}]},
                 {"key": "T-2", "kind": "task", "status": "done", "parent": "F-1",
                  "files": [{"path": "other-omi-squad/x.py", "action": "modify"}]}]
        board = SimpleNamespace(call=lambda *a, **k: tasks, show=lambda key: {"repo": "r"})
        for cell in ("omi-framework/omi-squad/x.py", "/ws/omi-framework/omi-squad/x.py:12", "omi-squad/x.py"):
            self.assertEqual(bug_files(board, "F-1", {"files": cell})[0]["path"], "omi-squad/x.py", cell)
        self.assertEqual(bug_files(board, "F-1", {"files": "other-omi-squad/x.py"})[0]["path"],
                         "other-omi-squad/x.py")

    def test_tie_goes_to_the_later_task(self):
        files = bug_files(self._board(), "F-1", {"files": "a/path.py, omi-skills/x/write_lint.py"})
        self.assertEqual(files[0]["path"], "omi-skills/x/write_lint.py")

    def test_no_match_gives_the_union(self):
        self.assertEqual(len(bug_files(self._board(), "F-1", {"files": "nothing"})), 3)

    def test_files_come_from_sub_tasks(self):
        # Catches: a group (whose Files are emptied by plan import) hiding the sub-tasks' Files a bug needs.
        items = [{"key": "F-1", "kind": "feature"},
                 {"key": "G-1", "kind": "task", "status": "done", "parent": "F-1", "sub_tasks": ["S-1"],
                  "files": [{"path": "group/only.py", "action": "modify"}]},
                 {"key": "S-1", "kind": "task", "status": "done", "parent": "G-1",
                  "files": [{"path": "a/path.py", "action": "modify"}]}]
        board = SimpleNamespace(call=lambda *a, **k: items, show=lambda key: {"repo": "r"})
        self.assertEqual([f["path"] for f in bug_files(board, "F-1", {"files": "a/path.py:169"})], ["a/path.py"])
        self.assertEqual([f["path"] for f in bug_files(board, "F-1", {"files": "group/only.py"})], ["a/path.py"])


class OpenQcBugs(unittest.TestCase):
    def test_title_is_the_one_create_bug_files(self):
        self.assertEqual(bug_title("OMI-9.1"), "Quality control OMI-9.1 failed")

    def test_only_the_exact_title_of_an_open_bug_counts(self):
        # Catches: a hand-filed "Quality control run is slow and failed", or a closed bug, blocking every run (F-157).
        items = [_bug("B-1", bug_title("OMI-9.1")),
                 _bug("B-2", "Quality control run is slow and failed"),
                 _bug("B-4", bug_title("OMI-9.2"), status="done"),
                 _bug("B-5", bug_title("OMI-9.3"), status="cancelled"),
                 _bug("B-6", bug_title("OMI-9.4"), kind="task")]
        board = SimpleNamespace(call=lambda *a, **k: items)
        self.assertEqual(open_qc_bugs(board, "repo"), ["B-1"])


if __name__ == "__main__":
    unittest.main()
