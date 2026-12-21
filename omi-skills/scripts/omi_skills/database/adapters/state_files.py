"""Filesystem adapter for the `.omi/state` store."""
from pathlib import Path

from omi_skills.shared.adapters import state_store


class StateFiles:
    def load_state(self, root) -> dict:
        return state_store.load_state(Path(root))

    def save_state(self, root, state: dict) -> None:
        state_store.save_state(Path(root), state)
