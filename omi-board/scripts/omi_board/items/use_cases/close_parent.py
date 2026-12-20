from ..ports import Ports

_FEATURE_LIKE = ("feature", "nfr", "change")
_CHILD = ("task", "bug", "chore")
_CLOSED = ("done", "cancelled")


def sync_parent(p: Ports, child_id: int) -> None:
    child = p.items.get_item(p.items.key_of(child_id))
    if child["kind"] not in _CHILD or child["parent_item_id"] is None:
        return
    sync_feature(p, child["parent_item_id"])


def sync_feature(p: Ports, parent_id: int) -> None:
    parent = p.items.get_item(p.items.key_of(parent_id))
    if parent["kind"] not in _FEATURE_LIKE or parent["status"] == "cancelled":
        return
    statuses = p.items.child_statuses(parent["id"])
    if not statuses:
        return
    all_closed = all(s in _CLOSED for s in statuses)
    if all_closed and parent["status"] != "done":
        new = "done"
    elif not all_closed and parent["status"] == "done":
        new = "todo"
    else:
        return
    p.items.log_event(parent["id"], "board", "status", parent["status"], new)
    p.items.update_item(parent["id"], {"status": new})
