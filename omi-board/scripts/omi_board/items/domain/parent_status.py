from .catalog import CLOSED_STATUSES


def parent_status(kind: str, current: str, children: list[str], has_plan: bool) -> str:
    if current == "cancelled" or not children:
        return current
    if any(s not in CLOSED_STATUSES for s in children):
        return "in_progress" if any(s not in ("todo", "cancelled") for s in children) else "todo"
    if not any(s == "done" for s in children):
        return "done"
    if kind == "epic" or not has_plan:
        return "done"
    return current if current in ("in_review", "in_qc", "done") else "in_review"
