"""The serialized merge queue (one item `merging` at a time).

Run inside transaction(): BEGIN IMMEDIATE makes check-then-insert atomic across processes.
"""
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def queue_add(p: Ports, key: str, actor: str) -> None:
    item = p.items.get_item(key)
    if p.coordination.queued_row(item["id"]):
        raise BoardError(f"{key} is already in the merge queue")
    p.coordination.insert_queue(item["id"])
    p.items.log_event(item["id"], actor, "queue", None, "queued")


def queue_next(p: Ports, actor: str) -> str | None:
    """Oldest queued item -> merging; None while another item is merging or nothing is queued."""
    if p.coordination.merging_exists():
        return None
    row = p.coordination.oldest_queued()
    if row is None:
        return None
    p.coordination.set_queue_state(row["id"], "merging")
    p.items.log_event(row["item_id"], actor, "queue", "queued", "merging")
    return row["key"]


def queue_requeue(p: Ports, key: str, actor: str) -> None:
    """Back to the end as `queued`: order is row id, so re-insert."""
    item = p.items.get_item(key)
    row = p.coordination.queued_row(item["id"])
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    p.coordination.delete_queue(row["id"])
    p.coordination.insert_queue(item["id"])
    p.items.log_event(item["id"], actor, "queue", row["state"], "queued")


def queue_done(p: Ports, key: str, actor: str) -> None:
    item = p.items.get_item(key)
    row = p.coordination.queued_row(item["id"])
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    p.coordination.delete_queue(row["id"])
    p.items.log_event(item["id"], actor, "queue", row["state"], None)


def queue_list(p: Ports) -> list[dict]:
    return p.coordination.queue_list()
