from ...shared.domain.errors import BoardError
from ..ports import Ports
from . import set_fields
from .check_parent import check as check_parent, check_repo


def _is_self_or_below(item_id, parent_row, p):
    seen = set()
    current = parent_row
    while current is not None and current["id"] not in seen:
        if current["id"] == item_id:
            return True
        seen.add(current["id"])
        current = p.items.get_item(p.items.key_of(current["parent_item_id"])) if current["parent_item_id"] else None
    return False


def move_items(p: Ports, keys: list[str], parent: str | None, actor: str) -> tuple[list[dict], list[str]]:
    parent_row = p.items.get_item(parent) if parent else None
    errors = []
    warnings = []
    if parent_row is not None and parent_row["status"] == "cancelled":
        errors.append(f"{parent} is cancelled")
    rows = []
    for key in keys:
        try:
            item = p.items.get_item(key)
        except BoardError as exc:
            errors.append(str(exc))
            continue
        rows.append(item)
        if item["plan_task_number"] is not None and item["plan_task_number"] > 0:
            errors.append(f"{key} is a task of {item['plan_path']}; import-plan would move it back")
        if parent_row is not None:
            try:
                check_parent(p, item["kind"], parent_row, item)
                check_repo(key, item["repo_path"], parent_row)
            except BoardError as exc:
                errors.append(str(exc))
            if _is_self_or_below(item["id"], parent_row, p):
                errors.append(f"{key} cannot go under itself")
            elif (item["repo_path"] and parent_row["repo_path"]
                  and item["repo_path"] != parent_row["repo_path"]):
                warnings.append(f"{key} is in {item['repo_path']}, {parent} in {parent_row['repo_path']}: "
                                "quality control and the release work per repo")
    if errors:
        raise BoardError("\n".join(dict.fromkeys(errors)))
    changes = []
    for item in rows:
        changed = set_fields.set_fields(p, item["key"], actor, parent=parent)
        changes.append({"key": item["key"], "changed": changed})
    return changes, warnings
