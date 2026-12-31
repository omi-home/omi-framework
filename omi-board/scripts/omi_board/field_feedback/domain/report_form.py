"""The report form: kind, `<plugin>: <short problem>` title and the required `## ` sections."""
import re

from omi_board.shared.domain.errors import BoardError

KINDS = ("bug", "change", "idea")
REQUIRED = ("What happened", "Expected", "Framework", "Reproduce")
_TITLE = re.compile(r"^\s*([A-Za-z0-9][\w.-]*):\s+\S")
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.M)


def sections(body: str) -> list[tuple[str, int, int]]:
    """Each `## ` section as (heading, start, end): its text is body[start:end], up to the next `## ` heading."""
    headings = list(_HEADING.finditer(body))
    return [(m.group(1), m.end(), headings[i + 1].start() if i + 1 < len(headings) else len(body))
            for i, m in enumerate(headings)]


def section(body: str, name: str) -> str | None:
    """The text under the first `## <name>`; None when there is none."""
    return next((body[start:end] for heading, start, end in sections(body) if heading.lower() == name.lower()), None)


def check_form(kind: str, title: str, body: str) -> None:
    if kind not in KINDS:
        raise BoardError(f"field-feedback: kind '{kind}' must be bug|change|idea")
    if not _TITLE.match(title):
        raise BoardError(f"field-feedback: title '{title}' must be '<plugin>: <short problem>'")
    if kind == "idea":
        if not body.strip():
            raise BoardError("field-feedback: the body is empty")
        return
    for name in REQUIRED:
        text = section(body, name)
        if text is None:
            raise BoardError(f"field-feedback: body is missing section ## {name}")
        if not text.strip():
            raise BoardError(f"field-feedback: section ## {name} is empty")
