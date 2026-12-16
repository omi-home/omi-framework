"""Board backups: copy board.db into backups/, keep the newest KEEP_BACKUPS."""
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..workspace_root import board_dir
from .connection import open_board

KEEP_BACKUPS = 10
_BACKUP = re.compile(r"^board-(\d{8}T\d{6}Z)(?:-(\d+))?\.db$")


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
