"""Files under `<project>/.omi-skills/`: baseline.json (shared), state.json and stop-guard (local)."""
import json
from pathlib import Path
from typing import Iterable

from .config import LEGACY_STATE_DIR as STATE_DIR  # moves to state_dir() in the next change

LOCAL_FILES = ("state.json", "stop-guard")


def ensure_state_dir(root: Path) -> Path:
    d = Path(root) / STATE_DIR
    d.mkdir(exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("\n".join(LOCAL_FILES) + "\n", encoding="utf-8")
    return d


def load_baseline(root: Path) -> set[str]:
    f = Path(root) / STATE_DIR / "baseline.json"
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
    f = Path(root) / STATE_DIR / "state.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(root: Path, state: dict) -> None:
    d = ensure_state_dir(root)
    (d / "state.json").write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
