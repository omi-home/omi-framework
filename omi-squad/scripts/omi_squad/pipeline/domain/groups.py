"""Refusals for a group and for a sub-task of a half done group (pure)."""
from ...shared.domain.kinds import TASK_KINDS, is_group


def half_done(item: dict) -> bool:
    """An item whose stage is none of null, `ready`, `done`."""
    return item.get("stage") not in (None, "ready", "done")


def refusal(item: dict, parent: dict | None) -> str | None:
    """Why `item` must not run, or None when it may."""
    key = item["key"]
    if is_group(item):
        if half_done(item):
            return f"it has sub-tasks and work of its own: run 'omi_squad.py split {key}'"
        return f"it has sub-tasks: run them instead: {', '.join(item['sub_tasks'])}"
    if parent and parent.get("kind") in TASK_KINDS and half_done(parent):
        parent_key = parent["key"]
        return f"{parent_key} above it has work of its own: run 'omi_squad.py split {parent_key}' first"
    return None
