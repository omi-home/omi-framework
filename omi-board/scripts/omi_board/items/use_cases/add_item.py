from ..domain.catalog import EPIC_CHILD_KINDS, KINDS, LEVELS, PRIORITIES, RISKS, check_value
from ..ports import Ports
from ..domain.catalog import _NOT_NULL, _FIELDS, STAGE_STATUS, STAGES
from omi_board.shared.domain.errors import BoardError


def add_item(p: Ports, prefix, kind, title, *, body="", priority="p2", risk=None, level=None, repo=None, parent=None, actor="main"):
    check_value("kind", kind, KINDS)
    check_value("priority", priority, PRIORITIES)
    check_value("risk", risk, RISKS)
    check_value("level", level, LEVELS)
    parent_row = p.items.get_item(parent) if parent else None
    if parent_row is not None:
        if kind == "epic":
            raise BoardError("an epic cannot have a parent")
        if parent_row["kind"] == "epic" and kind not in EPIC_CHILD_KINDS:
            raise BoardError(f"a {kind} cannot be in epic {parent_row['key']}: an epic holds only {', '.join(EPIC_CHILD_KINDS)}; put it under one of those")
    number = p.items.next_number()
    key = f"{prefix}-{number}"
    values = {"project_id": 1, "number": number, "key": key, "kind": kind, "title": title,
              "body": body, "priority": priority, "risk": risk, "repo_path": repo,
              "parent_item_id": parent_row["id"] if parent_row else None}
    if level is not None:
        values["level"] = level
    item_id = p.items.insert_item(values)
    p.items.log_event(item_id, actor, "created", None, title)
    return key
