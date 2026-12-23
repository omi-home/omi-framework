"""Slot claims shared by every background `run`/`fix` process: one OS lock per slot (the SlotLock port).

The OS frees a slot when its holding process dies, so a killed command's slot is free at once. `clean`
removes every lock file.
"""
import time

from ..domain.slot_names import _names
from ..ports import Ports
from ...shared.domain.squad import Squad

POLL_SECONDS = 5


def claim(p: Ports, sq: Squad, kind: str, key: str, wait: bool = True) -> str:
    """The first free slot of `kind` (eng, rev or gate) for item `key`; "" when none is free and not waiting."""
    lock = p.slot_lock
    while True:
        for slot in _names(sq, kind):
            if lock.try_claim(slot, key):
                return slot
        if not wait:
            return ""
        time.sleep(POLL_SECONDS)


def release(p: Ports, sq: Squad, slot: str) -> None:
    p.slot_lock.release(slot)
