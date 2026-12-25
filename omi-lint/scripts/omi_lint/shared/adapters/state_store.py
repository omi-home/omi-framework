"""Files in the state folder (`.omi/state/`, legacy `.omi-skills/`): baseline.json, state.json, stop-guard."""
import json
from pathlib import Path
from typing import Iterable

from .settings_file import state_dir


def ensure_state_dir(root: Path) -> Path:
    """The workspace is local only, so no .gitignore is written."""
    d = state_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_baseline(root: Path) -> set[str]:
    f = state_dir(root) / "baseline.json"
    if not f.is_file():
        return set()
    try:
        return set(json.loads(f.read_text(encoding="utf-8")).get("violations", []))
    except (json.JSONDecodeError, AttributeError):
        return set()


def write_baseline(root: Path, keys: Iterable[str]) -> None:
    d = ensure_state_dir(root)
    data = {"version": 1, "violations": sorted(set(keys))}
    (d / "baseline.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def filter_new(root: Path, violations: list) -> tuple[list, int]:
    """Split violations into (not in baseline, count in baseline). Read-only: a key missing now
    (other branch checked out) may come back, so only --write-baseline rewrites the file."""
    baseline = load_baseline(root)
    new = [v for v in violations if v.key not in baseline]
    return new, len(violations) - len(new)


def load_state(root: Path) -> dict:
    f = state_dir(root) / "state.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(root: Path, state: dict) -> None:
    d = ensure_state_dir(root)
    (d / "state.json").write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
