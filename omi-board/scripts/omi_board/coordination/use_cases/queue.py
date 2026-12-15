"""The serialized merge queue (one item `merging` at a time).

Run inside transaction(): BEGIN IMMEDIATE makes check-then-insert atomic across processes.
"""
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def _event(p: Ports, item_id, actor, field, old, new):
    p.items.log_event(item_id, actor, field, old, new)


def _queued(p: Ports, item):
    return p.coordination.queued_row(item["id"])


def queue_add(p: Ports, key: str, actor: str) -> None:
    item = p.items.get_item(key)
    if _queued(p, item):
        raise BoardError(f"{key} is already in the merge queue")
    p.coordination.insert_queue(item["id"])
    _event(p, item["id"], actor, "queue", None, "queued")


def queue_next(p: Ports, actor: str) -> str | None:
    """Oldest queued item -> merging; None while another item is merging or nothing is queued."""
    if p.coordination.merging_exists():
        return None
    row = p.coordination.oldest_queued()
    if row is None:
        return None
    p.coordination.set_queue_state(row["id"], "merging")
    _event(p, row["item_id"], actor, "queue", "queued", "merging")
    return row["key"]


def queue_requeue(p: Ports, key: str, actor: str) -> None:
    """Back to the end as `queued`: order is row id, so re-insert."""
    item = p.items.get_item(key)
    row = _queued(p, item)
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    p.coordination.delete_queue(row["id"])
    p.coordination.insert_queue(item["id"])
    _event(p, item["id"], actor, "queue", row["state"], "queued")


def queue_done(p: Ports, key: str, actor: str) -> None:
    item = p.items.get_item(key)
    row = _queued(p, item)
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    p.coordination.delete_queue(row["id"])
    _event(p, item["id"], actor, "queue", row["state"], None)


def queue_list(p: Ports) -> list[dict]:
    return p.coordination.queue_list()
