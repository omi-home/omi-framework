"""Connection, transactions, row updates and backups for `<root>/.omi/board/board.db`."""
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import schema

KEEP_BACKUPS = 10
_PREFIX = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
_BACKUP = re.compile(r"^board-(\d{8}T\d{6}Z)(?:-(\d+))?\.db$")
NOW_SQL = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


class BoardError(Exception):
    """A user error: unknown key, bad value, conflict. CLI exit 1."""


class RootError(Exception):
    """A bad root or config. CLI exit 2."""


def board_dir(root: Path) -> Path:
    return Path(root) / ".omi" / "board"


def check_root(root: Path) -> None:
    root = Path(root)
    if not root.is_dir():
        raise RootError(f"{root} is not a folder")
    if (root / ".git").exists():
        raise RootError(f"{root} is a git repository root; run it in the workspace folder that holds it")


def id_prefix(root: Path) -> str:
    path = Path(root) / ".omi" / "omi-setting.json"
    if not path.exists():
        return "OMI"
    try:
        setting = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RootError(f".omi/omi-setting.json: {exc}") from exc
    board = setting.get("board") if isinstance(setting, dict) else None
    value = board.get("idPrefix", "OMI") if isinstance(board, dict) else "OMI"
    if not isinstance(value, str) or not _PREFIX.match(value):
        raise RootError(f".omi/omi-setting.json: board.idPrefix '{value}' must be 2-10 capital letters or digits")
    return value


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


def open_board(root: Path) -> sqlite3.Connection:
    """Check the root and config, open (creating if needed) the board with its pragmas, migrate it."""
    root = Path(root)
    check_root(root)
    id_prefix(root)
    board_dir(root).mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(board_dir(root) / "board.db", timeout=5, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    _switch_to_wal(conn)
    schema.migrate(conn)
    if not conn.execute("SELECT 1 FROM projects WHERE id=1").fetchone():
        conn.execute("INSERT OR IGNORE INTO projects(id, name) VALUES (1, ?)", (root.resolve().name,))
    if os.name != "nt":
        _make_private(board_dir(root))
    return conn


def _make_private(folder: Path) -> None:
    """Off Windows account secrets are plain text in board.db (secret_box), so its files are owner-only."""
    for name in ("board.db", "board.db-wal", "board.db-shm"):
        path = folder / name
        try:
            if path.stat().st_mode & 0o777 != 0o600:
                path.chmod(0o600)
        except FileNotFoundError:
            pass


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


def _backup_order(path: Path):
    m = _BACKUP.match(path.name)
    return (m.group(1), int(m.group(2) or 0))


def backup(root: Path) -> Path:
    """Copy the board with the sqlite3 backup API into backups/, keep the newest KEEP_BACKUPS."""
    src = open_board(root)
    target_dir = board_dir(root) / "backups"
    target_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target, counter = target_dir / f"board-{stamp}.db", 0
    while target.exists():
        counter += 1
        target = target_dir / f"board-{stamp}-{counter}.db"
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    if os.name != "nt":   # same rule as _make_private: it holds the same secrets
        os.chmod(target, 0o600)
    existing = sorted((p for p in target_dir.iterdir() if _BACKUP.match(p.name)), key=_backup_order)
    for old in existing[:-KEEP_BACKUPS]:
        old.unlink()
    return target
