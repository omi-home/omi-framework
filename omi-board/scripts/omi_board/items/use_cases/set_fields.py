from ..domain.catalog import EPIC_CHILD_KINDS, TASK_KINDS, _FIELDS, _NOT_NULL, STAGE_STATUS, STAGES, STATUSES, check_value
from ..domain.groups import is_group
from . import close_parent
from .check_parent import check as check_parent, check_reopen, check_repo
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


_ACTIVE_STAGES = ("running", "fixing", "gate", "review", "merging")
_TASK_STATUSES = tuple(s for s in STATUSES if s != "in_qc")


def set_fields(p: Ports, key, actor, reason=None, **fields):
    item = p.items.get_item(key)
    if fields.get("status") in ("ready", "waiting"):
        raise BoardError(f"{key}: the board works out ready and waiting from the dependencies; use --status todo")
    hand_done = fields.get("status") == "done" and fields.get("stage") is None
    if fields.get("stage") is not None and "status" not in fields:
        check_value("stage", fields["stage"], STAGES)
        if fields["stage"] in STAGE_STATUS:
            fields["status"] = STAGE_STATUS[fields["stage"]]
    if fields.get("status") == "done" and "stage" not in fields and (
            item["stage"] is not None or (item["kind"] in TASK_KINDS and p.items.child_statuses(item["id"]))):
        fields["stage"] = "done"
    cancelling = fields.get("status") == "cancelled"
    if cancelling and not (reason and str(reason).strip()):
        raise BoardError(f"{key}: cancelled needs a reason (--reason <text>)")
    closing = cancelling or (hand_done and item["status"] != "done")
    if closing and item["stage"] in _ACTIVE_STAGES and item["status"] != "blocked":
        raise BoardError(f"{key}: cannot {'cancel' if cancelling else 'set done'} while the squad works on it (stage {item['stage']}); wait for it to stop")
    if closing and p.items.queue_state(item["id"]) == "merging":
        raise BoardError(f"{key}: cannot {'cancel' if cancelling else 'set done'} while it is merging")
    if reason is not None and not cancelling:
        raise BoardError("a cancel reason needs --status cancelled")
    if cancelling:
        deps = p.items.dependent_open_keys(item["id"])
        if deps:
            raise BoardError(f"{key}: cannot cancel, {', '.join(deps)} depend on it; remove the dependency in the plan first")
        fields.setdefault("stage", None)
    if not cancelling and ("status" in fields or "stage" in fields):
        group = is_group(item["kind"], p.items.child_statuses(item["id"]))
        reopening = "stage" not in fields and fields.get("status") == "todo" and item["status"] == "cancelled"
        if group and not reopening:
            raise BoardError(f"{key} has sub-tasks: its status follows them")
        if item["status"] == "cancelled" and fields.get("status") not in (None, "cancelled"):
            check_reopen(p, item)
    changes = {}
    shown = []
    for name, value in fields.items():
        if name not in _FIELDS:
            raise BoardError(f"unknown field {name}")
        column, allowed = _FIELDS[name]
        if name == "status" and item["kind"] not in EPIC_CHILD_KINDS:
            allowed = _TASK_STATUSES
        if value is None and name in _NOT_NULL:
            raise BoardError(f"{name} cannot be empty")
        check_value(name, value, allowed)
        old_show, new_show = item[column], value
        if name == "parent":
            parent = p.items.get_item(value) if value else None
            if parent and parent["id"] == item["id"]:
                raise BoardError(f"{key} cannot be its own parent")
            value = parent["id"] if parent else None
            if value != item["parent_item_id"]:
                check_parent(p, item["kind"], parent, item)
                check_repo(key, fields.get("repo", item["repo_path"]), parent)
            old_show, new_show = p.items.key_of(item[column]), fields[name]
        elif name == "milestone":
            value = p.items.milestone_id(value) if value else None
            old_show, new_show = p.items.milestone_name(item[column]), fields[name]
        if item[column] == value:
            continue
        changes[column] = value
        shown.append(name)
        p.items.log_event(item["id"], actor, name, old_show, new_show)
    if changes:
        p.items.update_item(item["id"], changes)
        reopened = (changes.get("status") == "todo" and item["status"] == "cancelled"
                    and is_group(item["kind"], p.items.child_statuses(item["id"])))
        if reopened:
            close_parent.sync_feature(p, item["id"])
        elif "status" in changes or "parent_item_id" in changes:
            close_parent.sync_parent(p, item["id"])
        if "parent_item_id" in changes and item["parent_item_id"] is not None:
            close_parent.sync_feature(p, item["parent_item_id"])
    if changes.get("status") == "cancelled":
        p.items.log_event(item["id"], actor, "cancelled", None, str(reason).strip())
        shown.append("cancelled")
    if closing and changes.get("status") in ("done", "cancelled") and p.items.delete_queued(item["id"]):
        p.items.log_event(item["id"], actor, "queue", "queued", None)
        shown.append("queue")
    if changes.get("stage") == "done" or changes.get("status") in ("done", "cancelled"):
        p.locks.unlock(key, actor)
    return shown
