"""The `## Occurrences` section of a report body: one `- <date> <project> <framework>` line per report."""
from .report_form import section, sections


def occurrence_line(today: str, project: str | None, body: str) -> str:
    framework = next((line.strip() for line in (section(body, "Framework") or "").splitlines() if line.strip()), "")
    return f"- {today} {project or 'a project'} {framework}".rstrip()


def _last_section(body: str) -> tuple[int, int] | None:
    return next(((start, end) for heading, start, end in reversed(sections(body)) if heading.lower() == "occurrences"),
                None)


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
