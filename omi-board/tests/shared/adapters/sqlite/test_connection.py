"""omi_board.shared.adapters.sqlite.connection: open_board, open_readonly, conventions."""
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timezone
from unittest import mock

from helpers import PLUGIN, SCRIPTS, make_root, run_cli
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.connection import open_board, open_readonly
from omi_board.shared.domain.errors import BoardError, RootError

_UPGRADE_COPY = re.compile(r"^board-before-v(\d+)-\d{8}T\d{6}Z\.db$")


class Connection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _old_board(self):
        """A board one version behind, with one row."""
        root = make_root(tempfile.mkdtemp(dir=self.tmp))
        with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:-1]):
            conn = open_board(root)
        conn.execute("INSERT INTO items(project_id, number, key, kind, title)"
                     " VALUES (1, 1, 'OMI-1', 'task', 'A')")
        conn.commit()
        conn.close()
        return root

    def _copies(self, root):
        return sorted((root / ".omi/board/backups").glob("board-before-v*.db"))

    def test_pending_reports_an_unfinished_upgrade(self):
        root = make_root(self.tmp)
        conn = open_board(root)
        self.assertFalse(schema.pending(conn))
        conn.close()
        root = self._old_board()
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertTrue(schema.pending(raw))
            schema.migrate(raw)
            self.assertFalse(schema.pending(raw))
        finally:
            raw.close()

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

    def test_upgrade_copies_the_old_board_and_notices_once(self):
        root = self._old_board()
        target_version = len(schema.MIGRATIONS)
        err = io.StringIO()
        with redirect_stderr(err):
            conn = open_board(root)
        try:
            self.assertEqual([r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, target_version + 1)))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT key, title FROM items")], [("OMI-1", "A")])
            copies = self._copies(root)
            self.assertEqual(len(copies), 1)
            copy = copies[0]
            match = _UPGRADE_COPY.match(copy.name)
            self.assertIsNotNone(match)
            self.assertEqual(int(match.group(1)), target_version)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o600)
            old = sqlite3.connect(copy)
            try:
                self.assertEqual([r[0] for r in old.execute("SELECT version FROM schema_version ORDER BY version")],
                                 list(range(1, target_version)))
                self.assertEqual([tuple(r) for r in old.execute("SELECT key, title FROM items")], [("OMI-1", "A")])
            finally:
                old.close()
            self.assertEqual(err.getvalue(),
                             f"omi-board: board upgraded to v{target_version}; the board before it: {copy}\n")
        finally:
            conn.close()

    def test_new_board_makes_no_copy_or_notice(self):
        root = make_root(self.tmp)
        err = io.StringIO()
        with redirect_stderr(err):
            conn = open_board(root)
        conn.close()
        self.assertEqual(self._copies(root), [])
        self.assertEqual(err.getvalue(), "")

    def test_second_open_makes_no_copy_or_notice(self):
        root = self._old_board()
        with redirect_stderr(io.StringIO()):
            open_board(root).close()
        copies = self._copies(root)
        self.assertEqual(len(copies), 1)
        err = io.StringIO()
        with redirect_stderr(err):
            open_board(root).close()
        self.assertEqual(self._copies(root), copies)
        self.assertEqual(err.getvalue(), "")

    def test_copy_failure_keeps_board_at_old_version(self):
        root = self._old_board()
        (root / ".omi/board/backups").write_text("not a folder", encoding="utf-8")
        with self.assertRaisesRegex(RootError, "backups"):
            open_board(root)
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in raw.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, len(schema.MIGRATIONS))))
            self.assertEqual([tuple(r) for r in raw.execute("SELECT key, title FROM items")], [("OMI-1", "A")])
        finally:
            raw.close()
        self.assertEqual(set((root / ".omi/board").iterdir()),
                         {root / ".omi/board/backups", root / ".omi/board/board.db"})

    def test_copy_failure_leaves_no_partial_file(self):
        root = self._old_board()
        target_version = len(schema.MIGRATIONS)
        real = sqlite3.connect

        def full_disk_copy(path, *args, **kwargs):
            conn = real(path, *args, **kwargs)
            if "backups" in str(path):
                conn.execute("PRAGMA max_page_count=1")
            return conn

        with mock.patch("omi_board.shared.adapters.sqlite.connection.sqlite3.connect", full_disk_copy):
            with self.assertRaisesRegex(RootError, "backups"):
                open_board(root)
        self.assertEqual(self._copies(root), [])
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in raw.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, target_version)))
        finally:
            raw.close()

    def test_upgrade_copy_name_avoids_collision(self):
        root = self._old_board()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        taken = root / ".omi/board/backups" / f"board-before-v{len(schema.MIGRATIONS)}-{stamp}.db"
        taken.parent.mkdir(parents=True)
        taken.write_text("taken", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            open_board(root).close()
        copies = self._copies(root)
        self.assertEqual(len(copies), 2)
        self.assertTrue(taken.exists())
        self.assertTrue(any(c.name.endswith(f"-{stamp}-1.db") for c in copies))

    def test_two_processes_open_an_old_board_at_once(self):
        root = self._old_board()
        code = (
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, sys.argv[2])\n"
            "from omi_board.shared.adapters.sqlite import schema\n"
            "from omi_board.shared.adapters.sqlite.connection import open_board\n"
            "conn = open_board(Path(sys.argv[1]))\n"
            "n = int(sys.argv[3])\n"
            "conn.execute(\"INSERT INTO items(project_id, number, key, kind, title) VALUES (1, ?, ?, 'task', ?)\","
            " (n, f'OMI-{n}', f'T{n}'))\n"
            "conn.commit()\n"
            "conn.close()\n"
        )
        procs = [subprocess.Popen([sys.executable, "-c", code, str(root), str(SCRIPTS), str(n)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for n in (2, 3)]
        results = [p.communicate(timeout=30) for p in procs]
        for proc, (_, err) in zip(procs, results):
            self.assertEqual(proc.returncode, 0, err)
        copies = self._copies(root)
        self.assertIn(len(copies), (1, 2))
        for copy in copies:
            old = sqlite3.connect(copy)
            try:
                self.assertEqual([r[0] for r in old.execute("SELECT version FROM schema_version ORDER BY version")],
                                 list(range(1, len(schema.MIGRATIONS))))
            finally:
                old.close()
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in raw.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, len(schema.MIGRATIONS) + 1)))
            self.assertEqual(sorted(raw.execute("SELECT key, title FROM items")),
                             [("OMI-1", "A"), ("OMI-2", "T2"), ("OMI-3", "T3")])
        finally:
            raw.close()

    def test_failed_upgrade_prints_the_copy_path_and_keeps_it_at_the_old_version(self):
        root = self._old_board()
        target_version = len(schema.MIGRATIONS)
        broken = [*schema.MIGRATIONS[:-1],
                  schema.MIGRATIONS[-1] + "\nINSERT INTO no_such_table VALUES (1);"]
        err = io.StringIO()
        with mock.patch.object(schema, "MIGRATIONS", broken), redirect_stderr(err):
            with self.assertRaises(sqlite3.OperationalError):
                open_board(root)
        copies = self._copies(root)
        self.assertEqual(len(copies), 1)
        self.assertEqual(err.getvalue(),
                         f"omi-board: the upgrade to v{target_version} did not finish; "
                         f"the board before it: {copies[0]}\n")
        self.assertNotIn("board upgraded", err.getvalue())
        old = sqlite3.connect(copies[0])
        try:
            self.assertEqual([r[0] for r in old.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, target_version)))
            self.assertEqual([tuple(r) for r in old.execute("SELECT key, title FROM items")], [("OMI-1", "A")])
        finally:
            old.close()
        raw = sqlite3.connect(root / ".omi/board/board.db")
        try:
            self.assertEqual([r[0] for r in raw.execute("SELECT version FROM schema_version ORDER BY version")],
                             list(range(1, target_version)))
        finally:
            raw.close()

    def test_failed_upgrade_of_new_board_prints_no_extra_line(self):
        root = make_root(self.tmp)
        err = io.StringIO()
        with mock.patch.object(schema, "MIGRATIONS", ["INSERT INTO no_such_table VALUES (1);"]), \
                redirect_stderr(err):
            with self.assertRaises(sqlite3.OperationalError):
                open_board(root)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(self._copies(root), [])

    def test_second_pending_check_under_lock_prevents_a_copy(self):
        root = self._old_board()
        err = io.StringIO()
        with mock.patch.object(schema, "pending", side_effect=[True, False]), redirect_stderr(err):
            open_board(root).close()
        self.assertEqual(self._copies(root), [])
        self.assertEqual(err.getvalue(), "")

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_upgrade_copy_is_private_while_it_is_written(self):
        root = self._old_board()
        modes = []
        real = sqlite3.connect

        def spy(path, *args, **kwargs):
            if "board-before-v" in str(path):
                modes.append(stat.S_IMODE(os.stat(path).st_mode))
            return real(path, *args, **kwargs)

        with mock.patch("omi_board.shared.adapters.sqlite.connection.sqlite3.connect", spy):
            with redirect_stderr(io.StringIO()):
                open_board(root).close()
        self.assertEqual(modes, [0o600])

    def test_upgrade_notice_does_not_pollute_json_stdout(self):
        root = self._old_board()
        code, out, err = run_cli(root, "list", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual([(item["key"], item["title"]) for item in data], [("OMI-1", "A")])
        self.assertIn("board upgraded to", err)
        self.assertEqual(len(self._copies(root)), 1)


if __name__ == "__main__":
    unittest.main()
