"""The squad itself: its settings and profiles, the workspace label, which verify entries cover a task's files."""
import hashlib
from dataclasses import dataclass
from pathlib import PurePath

from .errors import ConfigError


@dataclass(frozen=True)
class Squad:
    root: PurePath
    base_branch: str
    max_parallel: int
    max_attempts: int
    gate_slots: int
    profiles: dict
    apps: list
    label: str
    field_feedback: dict | None = None   # the project's `field_feedback` section; None without a workspace
    quality_control_docker: bool = False   # quality control gets the host's Docker
    constraints: str | None = None   # the project constraints file, relative to the workspace, with `/` separators


def label_of(path: str) -> str:
    """Docker label value for a workspace: same folder, same label, whatever the drive letter's case."""
    return hashlib.sha1(str(path).replace("\\", "/").lower().encode("utf-8")).hexdigest()[:10]


def _norm(path: str) -> str:
    path = path.strip().removeprefix("./").rstrip("/")
    return "" if path == "." else path


def _entries(app: dict, key: str) -> list[tuple[str, list[str]]]:
    """(command, paths) per entry of the app's `key`: a string has no paths; an object may name the paths it covers."""
    entries = []
    for i, entry in enumerate(app.get(key, []), 1):
        if isinstance(entry, str):
            entries.append((entry, []))
        elif isinstance(entry, dict) and isinstance(entry.get("run"), str) and entry["run"]:
            entries.append((entry["run"], [_norm(p) for p in entry.get("paths", [])]))
        else:
            raise ConfigError(f".omi/omi-setting.json: {app.get('path', '?')}: "
                              f"'{key}' entry {i} needs a non-empty 'run'")
    return entries


def verify_entries(app: dict) -> list[tuple[str, list[str]]]:
    """(command, paths) per `verify` entry; one without paths runs always."""
    return _entries(app, "verify")


def lint_entries(app: dict) -> list[tuple[str, list[str]]]:
    """(command, paths) per `lint` entry, the project's own linters."""
    return _entries(app, "lint")


def coverage_of(app: dict, command: str) -> str | None:
    """The `coverage` file (relative to the app) of the `verify` entry that runs `command`, if it has one."""
    return next((entry["coverage"] for entry in app.get("verify", [])
                 if isinstance(entry, dict) and entry.get("run") == command and entry.get("coverage")), None)


def related_of(app: dict, command: str) -> tuple[str, str] | None:
    """(run, match) of the `related` command of the `verify` entry that runs `command`, if it has one."""
    for i, entry in enumerate(app.get("verify", []), 1):
        if isinstance(entry, dict) and entry.get("run") == command and "related" in entry:
            related = entry["related"]
            if (isinstance(related, dict) and isinstance(related.get("run"), str)
                    and related["run"].count("{tests}") == 1
                    and isinstance(related.get("match"), str) and related["match"]):
                return related["run"], related["match"]
            raise ConfigError(f".omi/omi-setting.json: {app.get('path', '?')}: "
                              f"'verify' entry {i}: 'related' needs a 'run' with {{tests}} and a 'match'")
    return None


def covers(app_path: str, repo: str, paths: list[str], files: list[str]) -> bool:
    """True when `paths` is empty or a task file (repo-relative) equals or lies under one of them (relative to the
    app folder); a folder entry (ending in `/`) also matches a target inside it."""
    if not paths:
        return True
    base = _norm(app_path.removeprefix(repo).lstrip("/")) if repo else _norm(app_path)
    for path in paths:
        target = "/".join(x for x in (base, _norm(path)) if x)
        if not target or any(f == target or f.startswith(target + "/") or
                             (f.endswith("/") and (target == f.rstrip("/") or target.startswith(f))) for f in files):
            return True
    return False
