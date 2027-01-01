"""Board item kinds that run as tasks; any other kind (epic, feature, nfr, change) keeps its group."""

TASK_KINDS = ("task", "bug", "chore")


def is_group(item: dict) -> bool:
    """True when the item has at least one sub-task and is never run itself."""
    return bool(item.get("sub_tasks"))


def owner_of(item: dict, by_key: dict[str, dict]) -> str | None:
    """The feature above the item: walk up through parents of a task kind."""
    parent = item.get("parent")
    seen = set()
    while parent in by_key and by_key[parent].get("kind") in TASK_KINDS:
        if parent in seen:
            return None
        seen.add(parent)
        parent = by_key[parent].get("parent")
    return parent


def plan_feature(tasks: list[dict]) -> str | None:
    """The parent above the plan's tasks: the first parent that is not one of them."""
    keys = {task["key"] for task in tasks}
    for task in tasks:
        parent = task.get("parent")
        if parent not in keys:
            return parent
    return None
