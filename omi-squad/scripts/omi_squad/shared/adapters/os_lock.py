"""OS file locks (flock, msvcrt.locking on Windows): exclusive, non-blocking, freed by the OS when the holder dies."""
import os
from pathlib import Path


def try_lock(path: Path):
    """An open handle holding the lock of `path` (created with its folder), or None when another handle holds it."""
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
        return None
    return handle


def unlock(handle) -> None:
    """Free and close `handle`; None is a no-op."""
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
