"""Squad folders: the `.omi/squad/` tree, a task's run folder and its hub bare repo."""
from pathlib import Path

from .squad import Squad


def squad_dir(sq: Squad) -> Path:
    return sq.root / ".omi" / "squad"


def runs_dir(sq: Squad, key: str | None = None) -> Path:
    return squad_dir(sq) / "runs" / key if key else squad_dir(sq) / "runs"


def hub_path(sq: Squad, repo: str) -> Path:
    return squad_dir(sq) / "hub" / f"{repo.replace('/', '--')}.git"
