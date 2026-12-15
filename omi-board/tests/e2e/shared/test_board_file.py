"""Board file end to end through the CLI: bad root/prefix, backup command."""
import tempfile
import unittest

from helpers import make_root, run_cli


class BoardFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_refuses_repo_root_and_bad_prefix(self):
        root = make_root(self.tmp); (root / ".git").mkdir()
        self.assertEqual(run_cli(root, "backup")[0], 2)
        root2 = make_root(tempfile.mkdtemp(dir=self.tmp), {"version": 1, "board": {"idPrefix": "omi"}})
        code, _, err = run_cli(root2, "backup")
        self.assertEqual(code, 2); self.assertIn("board.idPrefix 'omi'", err)

    def test_backup_cli_json(self):
        root = make_root(self.tmp)
        code, out, _ = run_cli(root, "backup", "--json")
        self.assertEqual(code, 0); self.assertIn("board-", out)


if __name__ == "__main__":
    unittest.main()
