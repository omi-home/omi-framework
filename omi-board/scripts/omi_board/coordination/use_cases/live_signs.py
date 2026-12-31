"""Signs of life: one per item the squad works on, replaced on every beat, removed on exit.

Run inside transaction(): a beat of several items is one write (and one rollback on a bad key or state).
No item event: a sign every 30 seconds must not fill the history.
"""
from datetime import datetime, timezone

from ..ports import Ports
from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.stamps import stamp

KNOWN = ("working", "waiting_slot")


def beat(p: Ports, states: dict[str, tuple[str, int | None, int | None]]) -> None:
    for state, _, _ in states.values():
        if state not in KNOWN:
            raise BoardError(f"unknown live state '{state}'; known: {', '.join(KNOWN)}")
    items = {key: p.items.get_item(key) for key in states}   # an unknown key refuses the whole beat
    signed_at = stamp(datetime.now(timezone.utc))
    for key, item in items.items():
        state, done, total = states[key]
        p.coordination.upsert_live_sign(item["id"], state, signed_at, done, total)


def clear(p: Ports, keys: list[str]) -> None:
    for key in keys:
        p.coordination.delete_live_sign(p.items.get_item(key)["id"])


def live_signs(p: Ports) -> dict[str, dict]:
    return {s["key"]: {"state": s["state"], "at": s["at"], "done": s["done"], "total": s["total"]}
            for s in p.coordination.live_signs()}
