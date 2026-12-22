"""The `## Occurrences` section of a report body: one `- <date> <project> <framework>` line per report."""
import re

from .report_form import section

_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.M)


def occurrence_line(today: str, project: str | None, body: str) -> str:
    framework = next((line.strip() for line in (section(body, "Framework") or "").splitlines() if line.strip()), "")
    return f"- {today} {project or 'a project'} {framework}".rstrip()


def _last_section(body: str) -> tuple[int, int] | None:
    headings = list(_HEADING.finditer(body))
    for i in range(len(headings) - 1, -1, -1):
        if headings[i].group(1).lower() == "occurrences":
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            return headings[i].end(), end
    return None


def add_occurrence(body: str, line: str) -> str:
    span = _last_section(body)
    if span is None:
        return body.rstrip("\n") + "\n\n## Occurrences\n\n" + line + "\n"
    start, end = span
    inner = body[start:end].rstrip() or "\n"
    tail = body[end:]
    return body[:start] + inner + "\n" + line + "\n" + ("\n" + tail if tail else "")


def count_occurrences(body: str) -> int:
    span = _last_section(body)
    return 0 if span is None else sum(1 for l in body[span[0]:span[1]].splitlines() if l.startswith("- "))
