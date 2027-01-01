"""Parse an implementation plan (the omi-skills `plan` format): its header lines and one dict per `### Task <n>:`
section with its Files, Depends, Fixes, Risk, Level and Design. Examples inside ``` fences are never read as plan metadata."""
import re

from ...items.domain.catalog import LEVELS, RISKS
from ...shared.domain.errors import BoardError
from ...shared.domain.task_number import group_of, join, order, parse

_TITLE = re.compile(r"^# (.+?)(?:\s+(?:Implementation\s+)?Plan)?\s*$")
_TASK = re.compile(r"^### Task (\d+(?:\.\d+)*):\s*(.+?)\s*$")
_HEADING = re.compile(r"^#{1,3} ")
_FILES_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):\s*(.*)$")
_USES = re.compile(r"\(uses\s+[^)]+\)")
_DEPENDS = re.compile(r"\*\*Depends:\*\*\s*([^·]*)")
_FIXES = re.compile(r"(?:^|·)\s*\*\*Fixes:\*\*\s*([^·]*)")
_FIXES_WORD = re.compile(r"[A-Za-z0-9_-]+")
_RISK = re.compile(r"\*\*Risk:\*\*\s*(\S+)")
_LEVEL = re.compile(r"\*\*Level:\*\*\s*(\S+)(\s*\([^)]+\))?")
_DESIGN = re.compile(r"\*\*Design:\*\*\s*`([^`]+)`")
_TASK_REF = re.compile(r"Task\s+(\d+(?:\.\d+)*)(?:\s*[–-]\s*(?:Task\s+)?(\d+(?:\.\d+)*))?")
_LINE_SUFFIX = re.compile(r":[0-9][0-9,\-–]*$")
PLAN_LINK_KINDS = ("plan", "spec", "design")
PLAN_KINDS = ("feature", "nfr", "change")
_HEADER = {"**Goal:**": "goal", "**Spec:**": "spec", "**Type:**": "type", "**Epic:**": "epic", "**Milestone:**": "milestone"}


def _unfenced(lines):
    """Yield (line, inside_fence) so examples in ``` blocks are never read as plan metadata."""
    fenced = False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
            yield line, True
        else:
            yield line, fenced


def _paths(rest: str) -> list[str]:
    """Backticked paths of a Files bullet up to its first sentence end, skipping text inside (...), and dropping a
    `:12,40` line suffix. A span with a space is a path only when it stands in the path list: it is the bullet's
    first span, or only whitespace, commas, the word `and` and `(...)` groups stand between it and the previous
    path; after any other text it is prose and is skipped, while a span without a space keeps today's rule."""
    out, depth, i, seen, first = [], 0, 0, "", True
    while i < len(rest):
        ch = rest[i]
        if ch == "`":
            end = rest.find("`", i + 1)
            if end < 0:
                break
            span = rest[i + 1:end].strip()
            if depth == 0:
                if span and (" " not in span or first or _separators_only(seen)):
                    out.append(_LINE_SUFFIX.sub("", span))
                    seen = ""
                else:
                    seen += "x"   # a skipped span is prose: the gap is not separators-only any more
                first = False
            i = end + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch == "." and depth == 0 and rest[i + 1:i + 2] in ("", " ", "\t"):
            break   # the path list ended; what follows is prose, whose `code` is not a file
        elif depth == 0:
            seen += ch
        i += 1
    return out


def _separators_only(text: str) -> bool:
    """Only whitespace, commas and the word `and` — the text at depth 0 between the previous path and a span;
    `(...)` groups never reach it, as the loop only collects text at depth 0."""
    return not re.sub(r"\band\b", " ", text).strip(" ,\t")


def _depends(text: str) -> list[int | str]:
    found = set()
    for m in _TASK_REF.finditer(text):
        start, end = parse(m.group(1)), m.group(2)
        if end is None:
            found.add(start)
            continue
        end = parse(end)
        lo, hi = order(start), order(end)
        if (isinstance(start, str) != isinstance(end, str)
                or (isinstance(start, str) and lo[0] != hi[0])
                or lo > hi):
            raise BoardError(f"Depends: '{m.group(0)}' is no range: name each task")
        first, last = (lo[1], hi[1]) if isinstance(start, str) else (lo[0], hi[0])
        found.update(join(lo[0], n) if isinstance(start, str) else n for n in range(first, last + 1))
    return sorted(found, key=order)


def _names(text: str, path: str) -> bool:
    """`text` holds the last segment of `path`, alone or at the end of a path, not as a part of a longer file name."""
    return bool(re.search(rf"(?<![\w.-]){re.escape(path.rsplit('/', 1)[-1])}(?!\w|\.\w)", text))


def _parse_task(number: int | str, title: str, lines: list[str], plan_name: str = "plan") -> dict:
    task = {"number": number, "title": title, "body": "\n".join(lines).strip(), "files": [], "run_only": [], "unaffected": [],
            "depends": [], "fixes": [], "risk": None, "level": None, "design": None, "group": False}
    uses, edited, below, listed = set(), set(), [], False   # below: the lines after the Files list
    seen, in_files, got_depends, got_fixes, reason = set(), False, False, False, ""
    for line, fenced in _unfenced(lines):
        if fenced:
            in_files = False
            if listed:
                below.append(line)
            continue
        stripped = line.strip()
        if stripped.startswith("**Files:**"):
            in_files = listed = True
            continue
        bullet = _FILES_BULLET.match(stripped)
        if in_files and not bullet and re.match(r"[-*]\s", stripped) and not line[:1].isspace():
            raise BoardError(f"{plan_name}: Task {number}: Files line not understood: '{stripped}'"
                             " (use - Create:, - Modify:, - Test: or - Unaffected:)")
        if in_files and line[:1].isspace() and not bullet:
            continue   # an indented continuation of a bullet
        if in_files and bullet and bullet.group(1) == "Unaffected":
            if not re.search(r"\([^)]+\)", bullet.group(2)):
                raise BoardError(f"{plan_name}: Task {number}: Unaffected needs a reason in (...)")
            task["unaffected"].extend(p for p in _paths(bullet.group(2)) if p not in task["unaffected"])
            continue
        if in_files and bullet:
            only_uses = bullet.group(1) == "Test" and _USES.search(bullet.group(2))
            for path in _paths(bullet.group(2)):
                (uses if only_uses else edited).add(path)
                if path not in seen:
                    seen.add(path)
                    task["files"].append((bullet.group(1).lower(), path))
            continue
        in_files = False
        if listed:
            below.append(line)
        if not got_depends and (m := _DEPENDS.search(line)):
            task["depends"], got_depends = _depends(m.group(1)), True
        if not got_fixes and (m := _FIXES.search(line)):
            task["fixes"], got_fixes = list(dict.fromkeys(_FIXES_WORD.findall(m.group(1)))), True
        if task["risk"] is None and (m := _RISK.search(line)):
            risk = m.group(1).strip("*`.,").lower()
            if risk not in RISKS:
                raise BoardError(f"Task {number}: risk '{risk}' must be low, medium or high")
            task["risk"] = risk
        if task["level"] is None and (m := _LEVEL.search(line)):
            level = m.group(1).strip("*`.,").lower()
            if level not in LEVELS:
                raise BoardError(f"Task {number}: level '{level}' must be low, medium or high")
            task["level"] = level
            reason = (m.group(2) or "").strip()
        if task["design"] is None and (m := _DESIGN.search(line)):
            task["design"] = m.group(1)
    text = "\n".join(below)
    task["run_only"] = [path for _, path in task["files"] if path in uses - edited and not _names(text, path)]
    if task["level"] and task["risk"] and LEVELS.index(task["level"]) < RISKS.index(task["risk"]):
        if not reason:
            raise BoardError(f"{plan_name}: Task {number}: Level {task['level']} is below Risk {task['risk']}:"
                             f" raise it or give the reason, e.g. **Level:** {task['level']} (cherry-pick only)")
    return task


def parse_plan(text: str, name: str = "plan") -> dict:
    plan = {"title": None, "tasks": [], **{field: None for field in _HEADER.values()}}
    current = None   # (number, title, lines) of the task being read
    for line, fenced in _unfenced(text.lstrip("\ufeff").splitlines()):
        if not fenced and _HEADING.match(line):
            if current:
                plan["tasks"].append(_parse_task(*current, name))
                current = None
            if m := _TASK.match(line):
                current = (parse(m.group(1)), m.group(2), [])
            elif plan["title"] is None and (m := _TITLE.match(line)):
                plan["title"] = m.group(1)
            continue
        if current:
            current[2].append(line)
            continue
        for label, field in _HEADER.items():
            if not fenced and line.startswith(label) and plan[field] is None:
                plan[field] = line[len(label):].strip()
    if current:
        plan["tasks"].append(_parse_task(*current, name))
    by_number = {t["number"]: t for t in plan["tasks"]}
    for task in plan["tasks"]:
        parent = group_of(task["number"])
        if parent is None:
            continue
        group = by_number.get(parent)
        if group is None:
            raise BoardError(f"Task {task['number']}: the plan has no Task {parent}")
        group["group"] = True
        if task["design"] is None:
            task["design"] = group["design"]
    for task in plan["tasks"]:
        if task["group"]:
            task["files"], task["run_only"], task["unaffected"] = [], [], []
    return plan
