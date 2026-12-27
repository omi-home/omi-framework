"""lint_task: the content of `lint.json`, and which outside paths its `auto_files` covers."""
import unittest
from pathlib import PurePosixPath

import helpers  # noqa: F401
from omi_squad.shared.domain.lint_task import auto_covers, lint_task
from omi_squad.shared.domain.squad import Squad


def squad(apps=()):
    return Squad(root=PurePosixPath("ws"), base_branch="main", max_parallel=1, max_attempts=3, gate_slots=1,
                 profiles={}, apps=list(apps), label="x")


def item(*files, body="build it", repo="shop"):
    return {"key": "OMI-2", "repo": repo, "body": body, "files": [{"action": "modify", "path": f} for f in files]}


class LintTask(unittest.TestCase):
    def test_whole_task_of_two_plugins(self):
        apps = [{"path": "shop/api", "verify": ["go test ./...", {"run": "make lint", "paths": ["cmd"]}]},
                {"path": "shop", "verify": ["node --test"]},
                {"path": "other/web", "verify": ["npm test"]}]
        task = lint_task(squad(apps), item("api/a.go", "web/x.js", "api/b.go", "go.sum",
                                           body="x\n\n**Tests:** may drop (feature removed)"),
                         ["api/a.go"], lambda path: path.split("/")[0])
        self.assertEqual(task, {
            "repo": "shop", "base": "main",
            "files": ["api/a.go", "web/x.js", "api/b.go", "go.sum"],
            "auto_files": ["api/tests/", "api/docs/", "api/README.md", "web/tests/", "web/docs/", "web/README.md"],
            "allow": ["tests"], "excused": ["api/a.go"],
            "test_commands": [{"app": "api", "command": "go test ./..."}, {"app": "api", "command": "make lint"},
                              {"app": "", "command": "node --test"}],
            "report": "/runs/OMI-2/report.md"})

    def test_an_app_of_another_repo_gives_no_command(self):
        # Catches: a new test file called collected because another repo's command would run it.
        task = lint_task(squad([{"path": "other", "verify": ["npm test"]}]), item(), [], lambda path: "other")
        self.assertEqual(task["test_commands"], [])

    def test_markers_need_a_reason(self):
        for body, allow in (("**Tests:** may drop (feature removed)", ["tests"]),
                            ("**Comments:** may drop (dead code)", ["comments"]),
                            ("a\n  **Tests:** may drop (x)\n**Comments:** may drop ( y )", ["tests", "comments"]),
                            ("**Tests:** may drop", []), ("**Tests:** may drop ()", []),
                            ("**Tests:** may drop ( )", []), ("**Tests:** may drop (<why>)", []),
                            ("**Comments:** may drop", []), ("**Comments:** may drop ()", []),
                            ("**Comments:** may drop (<why>)", []),
                            ("see **Tests:** may drop (x)", []), (None, [])):
            with self.subTest(body=body):
                self.assertEqual(lint_task(squad(), item(body=body), [], None)["allow"], allow)

    def test_proof_marker_needs_a_reason(self):
        # Catches: the proof rule turned off without a word on why, or by the wording of the two other markers.
        for body, allow in (("**Proof:** not checked (docs only)", ["proof"]),
                            ("a\n  **Proof:** not checked ( x )\n**Tests:** may drop (y)", ["tests", "proof"]),
                            ("**Proof:** not checked", []), ("**Proof:** not checked ()", []),
                            ("**Proof:** not checked ( )", []), ("**Proof:** not checked (<reason>)", []),
                            ("**Proof:** may drop (x)", []), ("see **Proof:** not checked (x)", [])):
            with self.subTest(body=body):
                self.assertEqual(lint_task(squad(), item(body=body), [], None)["allow"], allow)

    def test_auto_covers_only_tests_docs_and_readme_of_a_listed_plugin(self):
        # Catches: test/doc files of a task's plugin being stopped for main instead of auto-added,
        # or code, another plugin's files or a nested tests/ or docs/ folder being auto-added.
        board = lint_task(squad(), item("omi-board/scripts/omi_board/items.py"), [], None)
        for path in ("omi-board/tests/test_items.py", "omi-board/docs/notes/x.md", "omi-board/README.md",
                     "omi-board/tests/items/adapters/test_sqlite_items.py"):
            with self.subTest(path=path):
                self.assertTrue(auto_covers(board, path))
        for path in ("omi-board/scripts/omi_board/items/use_cases/add_files.py", "omi-board/web/board.css",
                     "omi-squad/tests/test_x.py", "omi-squad/README.md", "tests/test_a.py",
                     "omi-board/scripts/omi_board/docs/x.py", "omi-board/scripts/omi_board/tests/test_x.py",
                     "omi-board/scripts/README.md", "omi-board/README.md.py"):
            with self.subTest(path=path):
                self.assertFalse(auto_covers(board, path))

    def test_files_without_a_folder_give_no_auto_files(self):
        self.assertEqual(lint_task(squad(), item("a.go"), [], None)["auto_files"], [])


if __name__ == "__main__":
    unittest.main()
