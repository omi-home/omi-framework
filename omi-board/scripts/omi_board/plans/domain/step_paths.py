"""Backticked file paths named in a task's step lines that are not listed in the task's Files."""
import re
from typing import Callable

_STEP = re.compile(r"^\s*-\s+\[[ x]\]\s+\*{0,2}Step\b")
_SPAN = re.compile(r"`([^`]+)`")


def unlisted(task: dict, known: Callable[[str], bool]) -> list[str]:
    covered = {path for _, path in task.get("files", [])} | set(task.get("unaffected", []))
    out = []
    for raw in task.get("body", "").splitlines():
        if not _STEP.match(raw):
            continue
        for span in _SPAN.findall(raw):
            path = span.strip()
            if " " in path or "/" not in path or "." not in path.rsplit("/", 1)[-1]:
                continue
            if path in covered or path in out:
                continue
            if known(path):
                out.append(path)
    return out
