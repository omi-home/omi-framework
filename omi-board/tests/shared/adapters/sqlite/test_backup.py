"""omi_board.shared.adapters.sqlite.backup: backup()."""
import os
import stat
import tempfile
import unittest

from helpers import make_root
from omi_board.shared.adapters.sqlite.backup import backup


class Backup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_backup_keeps_ten(self):
        root = make_root(self.tmp)
        for _ in range(12):
            backup(root)     # names must differ: include microseconds when the second repeats
        self.assertEqual(len(list((root / ".omi/board/backups").glob("board-*.db"))), 10)
        if os.name != "nt":   # a backup holds the same plain-text secrets as board.db
            for path in (root / ".omi/board/backups").glob("board-*.db"):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)


if __name__ == "__main__":
    unittest.main()
