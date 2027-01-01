from .catalog import TASK_KINDS

_RUNNING_STAGES = ("running", "fixing", "gate", "review", "merging")
_NOT_HALF_DONE = (None, "ready", "done")


def is_group(kind: str, child_statuses: list[str]) -> bool:
    return kind in TASK_KINDS and any(status != "cancelled" for status in child_statuses)


def half_done(stage: str | None) -> bool:
    return stage not in _NOT_HALF_DONE


def running(stage: str | None, status: str) -> bool:
    return stage in _RUNNING_STAGES and status != "blocked"
