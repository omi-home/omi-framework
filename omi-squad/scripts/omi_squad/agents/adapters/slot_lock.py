"""Slot locks under .omi/squad/slots/: a slot is held by an OS lock on `<slot>.live`, which dies with its process,
and `<slot>.lock` names the item holding it."""
import threading
from pathlib import Path

from ...shared.adapters import os_lock
from ...shared.domain.squad import Squad

# The OS lock handles this process holds, by `.live` path: wiring builds a fresh SlotLock for every call.
_HELD: dict[Path, object] = {}
_HELD_GUARD = threading.Lock()


class SlotLock:
    """The slot locks of `sq`'s workspace (`sq.root/.omi/squad/slots/<slot>.live` and `<slot>.lock`)."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def path(self, slot: str) -> Path:
        return self.sq.root / ".omi" / "squad" / "slots" / f"{slot}.lock"

    def _live(self, slot: str) -> Path:
        return self.path(slot).with_suffix(".live")

    def try_claim(self, slot: str, key: str) -> bool:
        """Take the slot's OS lock, then name `key` in its lock file, replacing what a dead holder left."""
        live = self._live(slot)
        handle = os_lock.try_lock(live)
        if handle is None:
            return False
        try:
            self.path(slot).write_text(key, encoding="utf-8")
        except BaseException:
            os_lock.unlock(handle)   # the caller gets no slot name, so nobody would release it
            raise
        with _HELD_GUARD:
            _HELD[live] = handle
        return True

    def release(self, slot: str) -> None:
        """Remove the slot's lock file, then free its OS lock when this process holds it. The `.live` file stays."""
        try:
            self.path(slot).unlink(missing_ok=True)
        finally:
            with _HELD_GUARD:
                handle = _HELD.pop(self._live(slot), None)
            os_lock.unlock(handle)
