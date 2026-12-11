"""Naming: slugs and the docker names derived from a workspace, a task and a profile."""
import re
from pathlib import Path

from .squad import Squad


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def workspace_name(sq: Squad) -> str:
    return slug(sq.root.name)


def group(sq: Squad, owner: str) -> str:
    """Docker Desktop group of a task (`owner` is its key, or "release")."""
    return f"{slug(owner)}-{workspace_name(sq)}"


def display_name(profile: str, model: str, effort: str, harness: str = "claudecode") -> str:
    """Claude Code keeps the old names; another harness's containers carry it last, so a moved profile gets a new one."""
    who = f"{profile}-{model.removeprefix('claude-')}-{effort}"
    return slug(who if harness == "claudecode" else f"{who}-{harness}")


def container_name(sq: Squad, owner: str, display: str) -> str:
    """Name of the owner's container `display`; the workspace label keeps same-named folders apart."""
    return f"{group(sq, owner)}-{display}-{sq.label[:6]}"


def _label(sq: Squad) -> str:
    return f"omi.squad={sq.label}"


def squad_dir(sq: Squad) -> Path:
    return sq.root / ".omi" / "squad"
