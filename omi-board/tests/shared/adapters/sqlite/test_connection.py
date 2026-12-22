"""omi_board.shared.adapters.sqlite.connection: open_board, open_readonly, conventions."""
import os
import re
import sqlite3
import stat
import tempfile
import threading
import unittest

from helpers import PLUGIN, make_root
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.connection import open_board, open_readonly
from omi_board.shared.domain.errors import BoardError


class Connection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_creates_db_with_conventions(self):
        # Catches: a table without PK/timestamps or a reference without a real FK.
        conn = open_board(make_root(self.tmp))
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            cols = {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}
            self.assertEqual(cols["id"]["pk"], 1, table)
            self.assertIn("created_at", cols, table); self.assertIn("updated_at", cols, table)
            fks = {r["from"] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
            self.assertEqual({c for c in cols if c.endswith("_id")} - fks, set(), table)
        conn.close()

    @unittest.skipIf(os.name == "nt", "_make_private runs off Windows only")
    def test_open_board_closes_the_connection_when_a_step_raises(self):
        # Catches: a leaked connection per failed open in the long-running web server.
        from unittest import mock
        conns = []
        real = sqlite3.connect

        def spy(*args, **kwargs):
            conns.append(real(*args, **kwargs))
            return conns[-1]

        error = PermissionError(1, "Operation not permitted")
        with mock.patch("sqlite3.connect", spy), \
                mock.patch("omi_board.shared.adapters.sqlite.connection._make_private", side_effect=error):
            with self.assertRaises(PermissionError) as ctx:
                open_board(make_root(self.tmp))
        self.assertIs(ctx.exception, error)
        with self.assertRaises(sqlite3.ProgrammingError):
            conns[0].execute("SELECT 1")

    def test_first_open_waits_for_wal_switch(self):
        # Catches (race found after 0.1.0, ~4% of 8 parallel first opens): `PRAGMA journal_mode=WAL` does not wait
        # on busy_timeout while another process holds the write lock, so it failed at once.
        root = make_root(self.tmp)
        (root / ".omi/board").mkdir(parents=True)
        other = sqlite3.connect(root / ".omi/board/board.db", isolation_level=None, check_same_thread=False)
        other.execute("CREATE TABLE x(y)"); other.execute("BEGIN IMMEDIATE")   # another process writing
        timer = threading.Timer(0.3, lambda: (other.execute("COMMIT"), other.close()))
        timer.start()
        try:
            conn = open_board(root)
        finally:
            timer.join()
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        conn.close()

    def test_board_at_current_version_opens(self):
        # Catches: a board at the code's version being refused.
        root = make_root(self.tmp)
        conn = open_board(root); conn.close()
        conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
        finally:
            conn.close()

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_open_board_makes_db_files_private(self):
        # Catches: account secrets (plain text off Windows) readable by other users of the machine.
        root = make_root(self.tmp)
        open_board(root).close()
        conn = open_board(root)
        for name in ("board.db", "board.db-wal", "board.db-shm"):
            path = root / ".omi/board" / name
            if path.exists():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, name)
        self.assertTrue((root / ".omi/board/board.db").exists())
        conn.close()

    def test_docs_list_every_table(self):
        # Catches: a schema change that forgets docs/database/board.md.
        conn = open_board(make_root(self.tmp))
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        conn.close()
        doc = (PLUGIN / "docs/database/board.md").read_text(encoding="utf-8")
        self.assertRegex(doc, r"```mermaid\s+erDiagram")
        for table in tables:
            self.assertRegex(doc, rf"\b{re.escape(table)}\b", table)

    def test_no_board(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(BoardError) as cm:
                open_readonly(make_root(empty))
        self.assertIn("no board yet", str(cm.exception))

    def test_relative_root(self):
        root = make_root(self.tmp + "/relbase/ws")
        open_board(root).close()
        parent = os.path.dirname(root.resolve())
        cwd = os.getcwd()
        os.chdir(parent)
        try:
            conn = open_readonly(type(root)(os.path.basename(root)))
            conn.close()
        finally:
            os.chdir(cwd)

    def test_readonly(self):
        root = make_root(self.tmp + "/ro")
        open_board(root).close()
        conn = open_readonly(root)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("UPDATE items SET title='x'")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
