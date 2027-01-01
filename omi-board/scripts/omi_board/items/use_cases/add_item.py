from ..domain.catalog import KINDS, LEVELS, PRIORITIES, RISKS, TASK_KINDS, check_value
from . import close_parent
from .check_parent import check as check_parent, check_repo
from ..ports import Ports


def add_item(p: Ports, prefix, kind, title, *, body="", priority="p2", risk=None, level=None, repo=None, parent=None, actor="main"):
    check_value("kind", kind, KINDS)
    check_value("priority", priority, PRIORITIES)
    check_value("risk", risk, RISKS)
    check_value("level", level, LEVELS)
    parent_row = p.items.get_item(parent) if parent else None
    check_parent(p, kind, parent_row)
    if repo is None and parent_row and parent_row["kind"] in TASK_KINDS:
        repo = parent_row["repo_path"]
    check_repo("the sub-task", repo, parent_row)
    number = p.items.next_number()
    key = f"{prefix}-{number}"
    values = {"project_id": 1, "number": number, "key": key, "kind": kind, "title": title,
              "body": body, "priority": priority, "risk": risk, "repo_path": repo,
              "parent_item_id": parent_row["id"] if parent_row else None}
    if level is not None:
        values["level"] = level
    item_id = p.items.insert_item(values)
    p.items.log_event(item_id, actor, "created", None, title)
    if parent_row:
        close_parent.sync_parent(p, item_id)
    return key
