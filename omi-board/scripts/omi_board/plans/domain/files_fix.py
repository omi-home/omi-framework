"""Insert `- Test: <path> (uses <module>)` lines at the end of a plan task's Files list."""
import re

from ...shared.domain.task_number import parse

_TASK = re.compile(r"^### Task (\d+(?:\.\d+)*):")
_FILES = re.compile(r"^\*\*Files:\*\*")
_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):")
_BACKTICK = re.compile(r"`([^`]+)`")
_HEADING = re.compile(r"^#{1,3} ")


def _existing(lines: list[str]) -> dict[int | str, set[str]]:
    """Task number -> paths already in its Files (a Files bullet's backticked spans, prose after excluded)."""
    found: dict[int | str, set[str]] = {}
    task = None
    in_files = False
    fenced = False
    for raw in lines:
        if raw.lstrip().startswith("```"):
            fenced = not fenced
            in_files = False
            continue
        if fenced:
            continue
        if task is not None and _HEADING.match(raw):
            task = None
            in_files = False
        if m := _TASK.match(raw):
            task = parse(m.group(1))
            in_files = False
            found.setdefault(task, set())
            continue
        if task is None:
            continue
        if _FILES.match(raw.strip()):
            in_files = True
            continue
        if in_files and (m := _BULLET.match(raw.strip())):
            rest = raw.strip()[m.end():]
            # A path counts even in `(uses ...)` of a line a prior fix wrote: the bullet text after the
            # first backtick span is still scanned here (the domain parse skips parens, this must not).
            found[task].update(span.strip() for span in _BACKTICK.findall(rest) if span.strip())
            continue
        if in_files and not (raw[:1].isspace() and raw.strip()):
            in_files = False
    return found


def add_tests(text: str, findings: list[dict], tasks: set[int | str]) -> tuple[str, list[tuple[int | str, str]]]:
    """Append one `- Test:` line per (task, test) missing-test finding of a task in `tasks`, once per path,
    to the end of that task's Files list. Returns (fixed text, the (task, path) pairs actually inserted).
    Every other line is left unchanged."""
    wanted: dict[int | str, list[tuple[str, str]]] = {}
    for finding in findings:
        task, test, module = finding.get("task"), finding.get("test"), finding.get("module")
        if task is None or test is None or module is None or task not in tasks:
            continue
        lines_for = wanted.setdefault(task, [])
        if test not in {path for path, _ in lines_for}:
            lines_for.append((test, module))
    if not wanted:
        return text, []

    lines = text.splitlines()
    present = _existing(lines)
    insert_at: dict[int | str, int] = {}
    task = None
    in_files = False
    fenced = False
    for i, raw in enumerate(lines):
        if raw.lstrip().startswith("```"):
            fenced = not fenced
            in_files = False
            continue
        if fenced:
            continue
        if task is not None and _HEADING.match(raw):
            task, in_files = None, False
        if m := _TASK.match(raw):
            task, in_files = parse(m.group(1)), False
            continue
        if task is None:
            continue
        stripped = raw.strip()
        if _FILES.match(stripped):
            in_files = True
            insert_at[task] = i + 1
            continue
        if in_files:
            if _BULLET.match(stripped):
                insert_at[task] = i + 1
            elif raw[:1].isspace() and stripped:
                insert_at[task] = max(insert_at[task], i + 1)
            else:
                in_files = False

    fresh = {task: [(path, module) for path, module in rows if path not in present.get(task, set())]
             for task, rows in wanted.items()}
    fresh = {task: rows for task, rows in fresh.items() if rows}
    if not fresh:
        return text, []

    at = {task: pos for task, pos in insert_at.items() if task in fresh}
    inserted = [(task, path) for task in fresh if task in at for path, _ in fresh[task]]
    for task in sorted(fresh, key=lambda n: at.get(n, -1), reverse=True):
        if task not in at:
            continue  # a task with no Files list keeps no line (shortcut: malformed plans are refused at import)
        lines[at[task]:at[task]] = [f"- Test: `{path}` (uses {module})" for path, module in fresh[task]]
    fixed = "\n".join(lines)
    if text.endswith("\n") or text.endswith("\r\n"):
        fixed += "\n"
    return fixed, inserted
