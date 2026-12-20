"""Merge locks: named OS locks under `.omi/squad/` (flock, msvcrt.locking on Windows) the OS frees when the holder dies."""
import os

from ...shared.domain.squad import Squad


class MergeLock:
    """The named locks of `sq`'s workspace (`sq.root/.omi/squad/<name>.lock`)."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def lock(self, name: str = "merge"):
        """(handle, acquired) for `.omi/squad/<name>.lock`, non-blocking."""
        path = self.sq.root / ".omi" / "squad" / f"{name}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return None, False
        return handle, True

    def held(self, name: str) -> bool:
        """True when another holder has the lock `name` (taken then released at once when free)."""
        handle, acquired = self.lock(name)
        if acquired:
            self.unlock(handle)
        return not acquired

    def unlock(self, handle) -> None:
        if handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
