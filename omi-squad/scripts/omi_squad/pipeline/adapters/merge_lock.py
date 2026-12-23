"""Merge locks: named OS locks under `.omi/squad/` (flock, msvcrt.locking on Windows) the OS frees when the holder dies."""
import time

from ...shared.adapters import os_lock
from ...shared.domain.squad import Squad

LIVE_LOCK_TRIES = 5
LIVE_LOCK_WAIT = 0.2


class MergeLock:
    """The named locks of `sq`'s workspace (`sq.root/.omi/squad/<name>.lock`)."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def lock(self, name: str = "merge"):
        """(handle, acquired) for `.omi/squad/<name>.lock`, non-blocking."""
        handle = os_lock.try_lock(self.sq.root / ".omi" / "squad" / f"{name}.lock")
        return handle, handle is not None

    def lock_live(self, name: str):
        """The handle of lock `name`, or None: a `status` probe can hold it for an instant, so it retries."""
        for attempt in range(LIVE_LOCK_TRIES):
            handle, acquired = self.lock(name)
            if acquired:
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
        os_lock.unlock(handle)
