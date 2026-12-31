"""omi_board.shared.adapters.sqlite.backup: backup()."""
import io
import os
import re
import stat
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from helpers import make_root
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.backup import backup
from omi_board.shared.adapters.sqlite.connection import open_board

_ROTATING = re.compile(r"^board-\d{8}T\d{6}Z(?:-\d+)?\.db$")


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

    def test_backup_keeps_the_upgrade_copy(self):
        root = make_root(self.tmp)
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:-1]):
            open_board(root).close()
        with redirect_stderr(io.StringIO()):
            open_board(root).close()
        copies = list((root / ".omi/board/backups").glob("board-before-v*.db"))
        self.assertEqual(len(copies), 1)
        for _ in range(12):
            backup(root)
        self.assertTrue(copies[0].exists())
        self.assertEqual(len([p for p in (root / ".omi/board/backups").glob("board-*.db")
                              if _ROTATING.match(p.name)]), 10)


if __name__ == "__main__":
    unittest.main()
