"""Slot claims shared by every background `run`/`fix` process: one lock file per slot, created exclusively.

A lock names the item holding the slot. It is stale, and taken over, when that item is no longer in an active
stage (its run crashed or was stopped). `clean` removes every lock.
"""
import time

from ..domain.slot_names import _names
from ..ports import Ports
from ...shared.domain.squad import Squad

ACTIVE_STAGES = ("running", "fixing", "review", "gate", "merging", "waiting")   # waiting: its session is kept
POLL_SECONDS = 5


def _stale(p: Ports, sq: Squad, slot: str) -> bool:
    lock = p.slot_lock
    holder = lock.holder(slot)
    if holder is None:
        return False   # released meanwhile: the next try decides
    if not holder:
        return False   # being written by a claim right now
    try:
        return p.board.show(holder)["stage"] not in ACTIVE_STAGES
    except Exception:   # noqa: BLE001  the holder item is gone from the board: nobody can release it
        return True


def claim(p: Ports, sq: Squad, kind: str, key: str, wait: bool = True) -> str:
    """The first free slot of `kind` (eng, rev or gate) for item `key`; "" when none is free and not waiting."""
    lock = p.slot_lock
    while True:
        for slot in _names(sq, kind):
            if lock.try_claim(slot, key):
                return slot
        for slot in _names(sq, kind):
            if _stale(p, sq, slot):
                lock.release(slot)
                if lock.try_claim(slot, key):
                    return slot
        if not wait:
            return ""
        time.sleep(POLL_SECONDS)


def release(p: Ports, sq: Squad, slot: str) -> None:
    p.slot_lock.release(slot)


def release_held(p: Ports, sq: Squad, kind: str, key: str) -> None:
    """Release every slot of `kind` whose lock names `key` (a killed holder's slot, e.g. a dead drainer's
    gate slot that `_stale` never frees while its stage is still active)."""
    lock = p.slot_lock
    for slot in _names(sq, kind):
        if lock.holder(slot) == key:
            lock.release(slot)
