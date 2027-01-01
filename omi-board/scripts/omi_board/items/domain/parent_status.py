from .catalog import CLOSED_STATUSES, TASK_KINDS


def parent_status(kind: str, current: str, children: list[str], has_plan: bool) -> str:
    if current == "cancelled" or not children:
        return current
    if kind in TASK_KINDS:
        if any(s not in CLOSED_STATUSES for s in children):
            return "in_progress" if any(s not in ("todo", "cancelled") for s in children) else "todo"
        return "done" if "done" in children else "todo"
    if any(s not in CLOSED_STATUSES for s in children):
        return "in_progress" if any(s not in ("todo", "cancelled") for s in children) else "todo"
    if kind == "epic" or not has_plan or "done" not in children:
        return "done"
    return current if current in ("in_review", "in_qc", "done") else "in_review"
