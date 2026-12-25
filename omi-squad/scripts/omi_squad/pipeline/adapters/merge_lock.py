"""Merge locks: named OS locks under `.omi/squad/` (flock, msvcrt.locking on Windows) the OS frees when the holder dies.

`lock_live("live-<key>")` signs the item while held, when this lock was built with signs: `start` on
acquiring, `stop` before freeing, so the next holder's sign is never cleared.
"""
import time

from ...shared.adapters import os_lock
from ...shared.domain.squad import Squad

LIVE_LOCK_TRIES = 5
LIVE_LOCK_WAIT = 0.2
LIVE_PREFIX = "live-"


class MergeLock:
    """The named locks of `sq`'s workspace (`sq.root/.omi/squad/<name>.lock`)."""

    def __init__(self, sq: Squad, signs=None):
        self.sq = sq
        self.signs = signs
        self._live_keys: dict[int, str] = {}

    def lock(self, name: str = "merge"):
        """(handle, acquired) for `.omi/squad/<name>.lock`, non-blocking."""
        handle = os_lock.try_lock(self.sq.root / ".omi" / "squad" / f"{name}.lock")
        return handle, handle is not None

    def lock_live(self, name: str):
        """The handle of lock `name`, or None: a `status` probe can hold it for an instant, so it retries."""
        for attempt in range(LIVE_LOCK_TRIES):
            handle, acquired = self.lock(name)
            if acquired:
                if self.signs is not None and name.startswith(LIVE_PREFIX):
                    key = name[len(LIVE_PREFIX):]
                    self._live_keys[id(handle)] = key
                    self.signs.start(key)
                return handle
            if attempt < LIVE_LOCK_TRIES - 1:
                time.sleep(LIVE_LOCK_WAIT)
        return None

    def held(self, name: str) -> bool:
        """True when another holder has the lock `name` (taken then released at once when free)."""
        handle, acquired = self.lock(name)
        if acquired:
            self.unlock(handle)
        return not acquired

    def unlock(self, handle) -> None:
        key = self._live_keys.pop(id(handle), None) if handle is not None else None
        if key is not None and self.signs is not None:
            self.signs.stop(key)   # before freeing, or the next holder's sign could be cleared
        os_lock.unlock(handle)
