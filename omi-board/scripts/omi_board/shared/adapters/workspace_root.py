"""Workspace root: board directory, root checks and id prefix."""
import json
import os
import re
from pathlib import Path

from ..domain.errors import RootError

_PREFIX = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")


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


def _make_private(folder: Path) -> None:
    """Off Windows account secrets are plain text in board.db (secret_box), so its files are owner-only."""
    for name in ("board.db", "board.db-wal", "board.db-shm"):
        path = folder / name
        try:
            st = path.stat()
            if st.st_mode & 0o777 != 0o600:
                path.chmod(0o600)
        except FileNotFoundError:
            pass
        except PermissionError:
            # Another user's file cannot be tightened by this one; a file of ours must not stay readable.
            if not hasattr(os, "getuid") or st.st_uid == os.getuid():
                raise
