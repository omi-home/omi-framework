"""`files-check` end to end: JSON output and no board lock."""
import tempfile
import unittest

from helpers import CHECK_MODULE as ITEMS, CHECK_PLAN as PLAN, make_check_repo as _repo, make_root, run_cli_json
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

    def test_cli_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            _repo(root)
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
            out = run_cli_json(root, "files-check", "docs/plans/p.md", "--repo", "r")
        self.assertEqual(out, {"missing": [{"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS,
                                              "line": line({"task": 1, "test": "omi-board/tests/test_c.py", "module": ITEMS})}]})


if __name__ == "__main__":
    unittest.main()
