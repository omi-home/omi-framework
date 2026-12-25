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
    """The first free slot of `kind` (eng, rev or gate) for item `key`; "" when none is free and not waiting.

    A gate claim that must wait signs the item `waiting_slot` after the first look finds no free slot,
    and `working` once it has one; other kinds and `wait=False` never sign."""
    lock = p.slot_lock
    signal_wait = kind == "gate" and wait and p.signs is not None
    waited = False
    while True:
        for slot in _names(sq, kind):
            if lock.try_claim(slot, key):
                if waited:
                    p.signs.working(key)
                return slot
        if not wait:
            return ""
        if signal_wait and not waited:
            waited = True
            p.signs.waiting(key)
        time.sleep(POLL_SECONDS)


def release(p: Ports, sq: Squad, slot: str) -> None:
    p.slot_lock.release(slot)
