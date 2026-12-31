"""SQLite connection for `<root>/.omi/board/board.db`: open, transactions, row updates."""
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..workspace_root import _make_private, board_dir, check_root, id_prefix
from ...domain.errors import BoardError, RootError
from . import schema

NOW_SQL = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


def _switch_to_wal(conn, wait_seconds: float = 5.0) -> None:
    """`PRAGMA journal_mode=WAL` returns "database is locked" at once, without busy_timeout, while another process
    holds the write lock; that happens when several processes create the board together. Retry like busy_timeout.
    Once the file is WAL it stays WAL, so later opens pass on the first try."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    if mode != "wal":
        raise RootError(f"board.db cannot use WAL mode (journal mode is {mode}); put the workspace on a local disk")


def _copy_before_upgrade(conn: sqlite3.Connection, root: Path) -> str | None:
    """Copy the board before the first missing migration, under the write lock so parallel opens make one copy.

    A separate lock connection holds BEGIN IMMEDIATE: sqlite3.Connection.backup deadlocks if its source
    connection holds a write transaction. Returns the notice to print after the migration succeeds."""
    if not schema.pending(conn):
        return None
    target_dir = board_dir(root) / "backups"
    lock = sqlite3.connect(board_dir(root) / "board.db", timeout=5, isolation_level=None)
    try:
        lock.execute("BEGIN IMMEDIATE")
        try:
            if not schema.pending(conn):     # another process already upgraded while we waited for the lock
                lock.execute("ROLLBACK")
                return None
            version = len(schema.MIGRATIONS)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            target, counter = target_dir / f"board-before-v{version}-{stamp}.db", 0
            dst = None
            created = False
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                while target.exists():
                    counter += 1
                    target = target_dir / f"board-before-v{version}-{stamp}-{counter}.db"
                dst = sqlite3.connect(target)
                created = True
                conn.backup(dst)
                dst.close()
                dst = None
                if os.name != "nt":   # same rule as _make_private: the copy holds the same secrets
                    os.chmod(target, 0o600)
            except (OSError, sqlite3.Error) as exc:
                if dst is not None:
                    dst.close()
                if created:
                    target.unlink(missing_ok=True)
                raise RootError(f"cannot copy board.db into {target_dir}: {exc}") from exc
        except BaseException:
            lock.execute("ROLLBACK")
            raise
        else:
            lock.execute("COMMIT")
        return f"omi-board: board upgraded to v{version}; the board before it: {target}"
    finally:
        lock.close()


def open_board(root: Path) -> sqlite3.Connection:
    """Check the root and config, open (creating if needed) the board with its pragmas, migrate it."""
    root = Path(root)
    check_root(root)
    id_prefix(root)
    board_dir(root).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(board_dir(root) / "board.db", timeout=5, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        _switch_to_wal(conn)
        notice = _copy_before_upgrade(conn, root)
        schema.migrate(conn)
        if notice:
            print(notice, file=sys.stderr)
        if not conn.execute("SELECT 1 FROM projects WHERE id=1").fetchone():
            conn.execute("INSERT OR IGNORE INTO projects(id, name) VALUES (1, ?)", (root.resolve().name,))
        if os.name != "nt":
            _make_private(board_dir(root))
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def transaction(conn):
    """One BEGIN IMMEDIATE transaction: the write lock is taken up front, so readers of max(number) never race."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def update_row(conn, table: str, row_id: int, **fields) -> None:
    """Set fields on one row plus updated_at. Table and field names come from code, never from input."""
    sets = ", ".join(f"{name}=?" for name in fields)
    sets = f"{sets}, updated_at={NOW_SQL}" if sets else f"updated_at={NOW_SQL}"
    conn.execute(f"UPDATE {table} SET {sets} WHERE id=?", (*fields.values(), row_id))


def open_readonly(root: Path) -> sqlite3.Connection:
    """Open board.db read-only; never creates or migrates (unlike open_board)."""
    check_root(root)
    path = (board_dir(root) / "board.db").resolve()
    if not path.exists():
        raise BoardError(f"no board yet in {root}; import a plan first")
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def board_file(conn) -> str:
    """The file of the main database (`""` for an in-memory board)."""
    return next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")


def data_version(conn) -> int:
    """`PRAGMA data_version`: bumps when another connection commits."""
    return conn.execute("PRAGMA data_version").fetchone()[0]
