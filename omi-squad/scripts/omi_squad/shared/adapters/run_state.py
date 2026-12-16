"""Per-item run state: `runs/<KEY>/state.json` (defaults merged under the saved dict), written atomically."""
import json
import os
from pathlib import Path

from ..domain.paths import runs_dir
from ..domain.squad import Squad

EMPTY_STATE = {"attempts": 0, "engineer_session": None, "reviewer_session": None,
               "engineer_session_harness": None, "reviewer_session_harness": None, "base_sha": None,
               "gated_sha": None, "reviewed_sha": None, "gated_patch_id": None, "reviewed_patch_id": None}


class RunState:
    """Squad-private state per item (`sq` is its settings)."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def load(self, key: str) -> dict:
        path = Path(runs_dir(self.sq, key)) / "state.json"
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return {**EMPTY_STATE, "recorded": [], "nits_recorded": [], **saved}

    def save(self, key: str, state: dict) -> None:
        path = Path(runs_dir(self.sq, key)) / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name("state.json.tmp")
        tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
