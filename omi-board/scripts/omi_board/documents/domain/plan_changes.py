from dataclasses import dataclass

from omi_board.plans.domain.plan_parser import _HEADING, _TASK, _unfenced, parse_plan

_PART_NAMES = ("Global Constraints", "Acceptance criteria")
_STEP_PREFIXES = ("- [ ] **Step", "- [x] **Step")


@dataclass(frozen=True)
class PlanChanges:
    tasks: tuple[int, ...] = ()
    new_tasks: tuple[int, ...] = ()
    parts: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.tasks or self.new_tasks or self.parts)


def _trim(lines: list[str]) -> tuple[str, ...]:
    while lines and lines[-1] == "":
        lines.pop()
    return tuple(lines)


def _sections(text: str) -> dict[int, list[str]]:
    sections, number, lines = {}, None, []
    for line, fenced in _unfenced(text.lstrip("\ufeff").splitlines()):
        if not fenced and _HEADING.match(line):
            if number is not None:
                sections[number] = lines
            number, lines = None, []
            if m := _TASK.match(line):
                number = int(m.group(1))
        elif number is not None:
            lines.append(line)
    if number is not None:
        sections[number] = lines
    return sections


def _interfaces(lines: list[str]) -> tuple[str, ...]:
    start = next((i for i, line in enumerate(lines) if line.startswith("**Interfaces:**")), None)
    if start is None:
        return ()
    out = []
    for line in lines[start:]:
        if line.startswith(_STEP_PREFIXES):
            break
        out.append(line.rstrip())
    return _trim(out)


def _parts(text: str) -> dict[str, tuple[str, ...]]:
    found, current, lines = {}, None, []
    for line, fenced in _unfenced(text.lstrip("\ufeff").splitlines()):
        if not fenced and _HEADING.match(line):
            if current is not None:
                found[current] = _trim(lines)
                current, lines = None, []
            if line.startswith("## ") and line[3:].strip() in _PART_NAMES:
                current = line[3:].strip()
        elif current is not None:
            lines.append(line.rstrip())
    if current is not None:
        found[current] = _trim(lines)
    return found


def changes(old: str, new: str) -> PlanChanges:
    old_tasks = {t["number"]: t for t in parse_plan(old)["tasks"]}
    new_tasks = {t["number"]: t for t in parse_plan(new)["tasks"]}
    old_sections, new_sections = _sections(old), _sections(new)
    old_parts, new_parts = _parts(old), _parts(new)
    tasks = [n for n in sorted(old_tasks) if n not in new_tasks]
    added = []
    for number in sorted(new_tasks):
        if number not in old_tasks:
            added.append(number)
            continue
        old_paths = {p for _, p in old_tasks[number]["files"]}
        new_paths = {p for _, p in new_tasks[number]["files"]}
        if (old_paths - new_paths
                or _interfaces(old_sections.get(number, [])) != _interfaces(new_sections.get(number, []))):
            tasks.append(number)
    parts = [name for name in _PART_NAMES if old_parts.get(name) != new_parts.get(name)]
    return PlanChanges(tuple(sorted(tasks)), tuple(added), tuple(parts))


def task_at(text: str, line: int) -> int | None:
    number = None
    for current, (content, fenced) in enumerate(_unfenced(text.lstrip("\ufeff").splitlines()), 1):
        if not fenced and (m := _TASK.match(content)):
            number = int(m.group(1))
        if current == line:
            return number
    return None
