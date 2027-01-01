"""Read a plan's `Create:` lines as omi-board's plan import does (only inside a task's `**Files:**` block; patterns
copied — omi-skills cannot import omi-board), with one difference: an unindented bullet of another kind here ends
the Files block, while the plan import refuses that plan.
"""
import re

_TASK = re.compile(r"^### Task (\d+(?:\.\d+)?):\s*(.+?)\s*$")
_HEADING = re.compile(r"^#{1,3} ")
_FILES_BULLET = re.compile(r"^[-*]\s+(Create|Modify|Test|Unaffected):\s*(.*)$")
_NO_TEST = re.compile(r"\(no test:\s*[^)\s][^)]*\)", re.IGNORECASE)
_LINE_SUFFIX = re.compile(r":[0-9][0-9,\-–]*$")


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
    `:12,40` line suffix (copied from omi-board). A span with a space is a path only when it stands in the path
    list: it is the bullet's first span, or only whitespace, commas, the word `and` and `(...)` groups stand
    between it and the previous path; after any other text it is prose and is skipped, while a span without a
    space keeps today's rule."""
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
                    seen += "x"   # a skipped prose span is prose: a spaced span after it is not a path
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


def parse_creates(plan_text: str) -> list[tuple[int | str, str, bool]]:
    """(task number, created path, has a `(no test: <reason>)` note) for every `- Create:`
    in a task's **Files:** block. The note covers every path of its bullet. A task with
    sub-tasks creates nothing, as omi-board takes no Files from a group."""
    found: list[tuple[int | str, str, bool]] = []
    groups: set[int] = set()
    task: int | str = 0
    in_task = False
    in_files = False
    for line, fenced in _unfenced(plan_text.lstrip("\ufeff").splitlines()):
        if fenced:
            in_files = False
            continue
        if _HEADING.match(line):
            in_files = False
            if m := _TASK.match(line):
                number = m.group(1)
                if "." in number:
                    task, in_task = number, True
                    groups.add(int(number.split(".", 1)[0]))
                else:
                    task, in_task = int(number), True
            else:
                in_task = False
            continue
        if not in_task:
            continue
        stripped = line.strip()
        if stripped.startswith("**Files:**"):
            in_files = True
            continue
        if not in_files:
            continue
        bullet = _FILES_BULLET.match(stripped)
        if bullet:
            if bullet.group(1) == "Create":
                noted = bool(_NO_TEST.search(bullet.group(2)))
                for path in _paths(bullet.group(2)):
                    found.append((task, path, noted))
            continue
        if line[:1].isspace():
            continue   # an indented continuation of a bullet
        in_files = False
    return [row for row in found if row[0] not in groups]
