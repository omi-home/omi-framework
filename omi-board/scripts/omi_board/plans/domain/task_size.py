"""Size warnings for a plan's tasks: source files and Interface rules in one task."""
import re

from .plan_parser import _unfenced
from .plan_paths import is_test

FILE_LIMIT = 4
RULE_LIMIT = 12
_SIZE = re.compile(r"\*\*Size:\*\*\s*\S")
_RULE = re.compile(r"^(?:[-*]\s|\d+\.\s)")
_SEPARATOR = re.compile(r"^\|[\s:|-]*-[\s:|-]*\|$")


def _source_files(task: dict) -> int:
    return sum(1 for _, path in task["files"]
               if not is_test(path) and not path.endswith(".md") and "docs" not in path.split("/")[:-1])


def _rules(body: str) -> int:
    lines = body.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("**Interfaces:**")), None)
    if start is None:
        return 0
    count, in_table, separator = 0, False, False
    for line, fenced in _unfenced(lines[start + 1:]):
        if fenced:
            continue
        stripped = line.strip()
        if stripped.startswith("- ["):
            break
        if stripped.startswith("|"):
            if not in_table:
                in_table, separator = True, False
            elif _SEPARATOR.fullmatch(stripped):
                separator = True
            elif separator:
                count += 1
            continue
        in_table, separator = False, False
        if _RULE.match(stripped):
            count += 1
    return count


def _has_size_reason(body: str) -> bool:
    return any(not fenced and _SIZE.search(line) for line, fenced in _unfenced(body.splitlines()))


def size_warnings(plan: dict) -> list[str]:
    out = []
    for task in plan["tasks"]:
        if task.get("group"):
            continue
        body = task.get("body", "")
        if _has_size_reason(body):
            continue
        files, rules = _source_files(task), _rules(body)
        if files > FILE_LIMIT or rules > RULE_LIMIT:
            out.append(f"Task {task['number']}: {files} source files (limit {FILE_LIMIT}),"
                       f" {rules} rules (limit {RULE_LIMIT}): split it, or add '**Size:** <reason>'")
    return out
