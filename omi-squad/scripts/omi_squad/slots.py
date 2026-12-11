"""Slot claims shared by every background `run`/`fix` process: one lock file per slot, created exclusively.

A lock names the item holding the slot. It is stale, and taken over, when that item is no longer in an active
stage (its run crashed or was stopped). `clean` removes every lock.
"""
import os
import time

from .shared.adapters.board_client import BoardClient
from .shared.domain.squad import Squad

ACTIVE_STAGES = ("running", "fixing", "review", "gate", "merging", "waiting")   # waiting: its session is kept
POLL_SECONDS = 5


def _names(sq: Squad, kind: str) -> list[str]:
    if kind == "eng":
        return [f"eng-{n}" for n in range(1, sq.max_parallel + 1)]
    if kind == "rev":
        return [f"rev-{n}" for n in range(1, sq.max_parallel + 1)]
    if kind == "gate":
        return [f"gate-{n}" for n in range(1, min(sq.gate_slots, sq.max_parallel) + 1)]
    raise ValueError(f"unknown slot kind {kind}")


def _lock(sq: Squad, slot: str):
    return sq.root / ".omi" / "squad" / "slots" / f"{slot}.lock"


def _try(sq: Squad, slot: str, key: str) -> bool:
    path = _lock(sq, slot)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
    return True


def _stale(sq: Squad, board: BoardClient, slot: str) -> bool:
    try:
        holder = _lock(sq, slot).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return False   # released meanwhile: the next _try decides
    if not holder:
        return False   # being written by a claim right now
    try:
        return board.show(holder)["stage"] not in ACTIVE_STAGES
    except Exception:   # noqa: BLE001  the holder item is gone from the board: nobody can release it
        return True


def claim(sq: Squad, board: BoardClient, kind: str, key: str, wait: bool = True) -> str:
    """The first free slot of `kind` (eng, rev or gate) for item `key`; "" when none is free and not waiting."""
    while True:
        for slot in _names(sq, kind):
            if _try(sq, slot, key):
                return slot
        for slot in _names(sq, kind):
            if _stale(sq, board, slot):
                _lock(sq, slot).unlink(missing_ok=True)
                if _try(sq, slot, key):
                    return slot
        if not wait:
            return ""
        time.sleep(POLL_SECONDS)


def release(sq: Squad, slot: str) -> None:
    _lock(sq, slot).unlink(missing_ok=True)


def release_held(sq: Squad, kind: str, key: str) -> None:
    """Release every slot of `kind` whose lock names `key` (a killed holder's slot, e.g. a dead drainer's
    gate slot that `_stale` never frees while its stage is still active)."""
    for slot in _names(sq, kind):
        lock = _lock(sq, slot)
        try:
            holder = lock.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            continue
        if holder == key:
            release(sq, slot)
