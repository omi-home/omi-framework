from ..domain.catalog import CLOSED_STATUSES, EPIC_CHILD_KINDS, TASK_KINDS
from ..domain.groups import half_done, is_group
from ..domain.parent_status import parent_status
from ..ports import Ports

_FOLLOW_KINDS = EPIC_CHILD_KINDS + ("epic",) + TASK_KINDS


def sync_parent(p: Ports, child_id: int) -> None:
    child = p.items.get_item(p.items.key_of(child_id))
    if child["parent_item_id"] is not None:
        sync_feature(p, child["parent_item_id"])


def sync_feature(p: Ports, parent_id: int) -> None:
    seen = set()
    current_id = parent_id
    while current_id is not None and current_id not in seen:
        seen.add(current_id)
        parent = p.items.get_item(p.items.key_of(current_id))
        if parent["kind"] not in _FOLLOW_KINDS:
            return
        statuses = p.items.child_statuses(parent["id"])
        group = is_group(parent["kind"], statuses)
        finished = parent["stage"] == "done" and not group
        if parent["kind"] in TASK_KINDS and (half_done(parent["stage"]) or finished):
            current_id = parent["parent_item_id"]
            continue
        if group and not half_done(parent["stage"]):
            p.findings.release(parent["key"], "board")
        new = parent_status(parent["kind"], parent["status"], statuses, parent["plan_path"] is not None)
        changes = {}
        if any(s not in CLOSED_STATUSES for s in statuses):
            changes["plan_review"] = None
            changes["plan_review_findings"] = None
        if new != parent["status"]:
            p.items.log_event(parent["id"], "board", "status", parent["status"], new)
            changes["status"] = new
        if group and parent["stage"] is not None:
            p.items.log_event(parent["id"], "board", "stage", parent["stage"], None)
            changes["stage"] = None
        if changes:
            p.items.update_item(parent["id"], changes)
        current_id = parent["parent_item_id"]
