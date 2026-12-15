"""Slot lock files: one exclusive file per slot under .omi/squad/slots/, naming its holder."""
import os
from pathlib import Path

from ...shared.domain.squad import Squad


class SlotLock:
    """The slot lock files of `sq`'s workspace (`sq.root/.omi/squad/slots/<slot>.lock`)."""

    def __init__(self, sq: Squad):
        self.sq = sq

    def path(self, slot: str) -> Path:
        return self.sq.root / ".omi" / "squad" / "slots" / f"{slot}.lock"

    def try_claim(self, slot: str, key: str) -> bool:
        path = self.path(slot)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key)
        return True

    def holder(self, slot: str) -> str | None:
        try:
            return self.path(slot).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None

    def release(self, slot: str) -> None:
        self.path(slot).unlink(missing_ok=True)
