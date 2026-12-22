from ..domain.catalog import CLOSED_STATUSES, EPIC_CHILD_KINDS, PARENTED_KINDS
from ..ports import Ports


def sync_parent(p: Ports, child_id: int) -> None:
    child = p.items.get_item(p.items.key_of(child_id))
    if child["kind"] not in PARENTED_KINDS or child["parent_item_id"] is None:
        return
    sync_feature(p, child["parent_item_id"])


def sync_feature(p: Ports, parent_id: int) -> None:
    parent = p.items.get_item(p.items.key_of(parent_id))
    if parent["kind"] not in EPIC_CHILD_KINDS or parent["status"] == "cancelled":
        return
    statuses = p.items.child_statuses(parent["id"])
    if not statuses:
        return
    all_closed = all(s in CLOSED_STATUSES for s in statuses)
    if all_closed and parent["status"] != "done":
        new = "done"
    elif not all_closed and parent["status"] == "done":
        new = "todo"
    else:
        return
    p.items.log_event(parent["id"], "board", "status", parent["status"], new)
    p.items.update_item(parent["id"], {"status": new})
