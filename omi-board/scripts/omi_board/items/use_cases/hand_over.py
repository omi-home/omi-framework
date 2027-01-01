from ...shared.domain.errors import BoardError
from ..domain.catalog import TASK_KINDS
from ..domain.groups import half_done, running
from ..ports import Ports
from . import close_parent, set_fields


def hand_over(p: Ports, key: str, to: str, actor: str) -> None:
    group = p.items.get_item(key)
    sub = p.items.get_item(to)
    if sub["parent_item_id"] != group["id"] or group["kind"] not in TASK_KINDS:
        raise BoardError(f"{to} is no sub-task of {key}")
    if p.items.queue_state(group["id"]) is not None:
        raise BoardError(f"{key} is in the merge queue: run merge first")
    if running(group["stage"], group["status"]):
        raise BoardError(f"{key} is running (stage {group['stage']}): wait for its stop line")
    if not half_done(group["stage"]):
        raise BoardError(f"{key} has no started work to hand over")
    if sub["status"] != "todo" or sub["stage"] not in (None, "ready"):
        raise BoardError(f"{to} has already started")
    p.locks.unlock(key, actor)
    p.locks.lock(to, actor)
    set_fields.set_fields(p, to, actor, stage="waiting", status="in_progress")
    p.items.update_item(group["id"], {"stage": None})
    p.items.log_event(group["id"], actor, "stage", group["stage"], None)
    p.items.log_event(group["id"], actor, "handed_over", None, to)
    close_parent.sync_feature(p, group["id"])
