"""Squad folders: the `.omi/squad/` tree, a task's run folder and its hub bare repo."""
from pathlib import PurePath

from .squad import Squad


def squad_dir(sq: Squad) -> PurePath:
    return sq.root / ".omi" / "squad"


def runs_dir(sq: Squad, key: str | None = None) -> PurePath:
    return squad_dir(sq) / "runs" / key if key else squad_dir(sq) / "runs"


def qc_work_dir(sq: Squad, key: str) -> PurePath:
    """Scratch folder of a quality control run with the host's Docker: its throwaway workspaces live here."""
    return squad_dir(sq) / "qc-work" / key


def hub_path(sq: Squad, repo: str) -> PurePath:
    return squad_dir(sq) / "hub" / f"{repo.replace('/', '--')}.git"
