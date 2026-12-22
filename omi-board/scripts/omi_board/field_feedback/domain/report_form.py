"""The report form: kind, `<plugin>: <short problem>` title and the required `## ` sections."""
import re

from omi_board.shared.domain.errors import BoardError

KINDS = ("bug", "change")
REQUIRED = ("What happened", "Expected", "Framework", "Reproduce")
_TITLE = re.compile(r"^\s*([A-Za-z0-9][\w.-]*):\s+\S")
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.M)


def section(body: str, name: str) -> str | None:
    """The text under the first `## <name>` up to the next `## ` heading; None when there is none."""
    headings = list(_HEADING.finditer(body))
    for i, m in enumerate(headings):
        if m.group(1).lower() == name.lower():
            end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
            return body[m.end():end]
    return None


def check_form(kind: str, title: str, body: str) -> None:
    if kind not in KINDS:
        raise BoardError(f"field-feedback: kind '{kind}' must be bug|change")
    if not _TITLE.match(title):
        raise BoardError(f"field-feedback: title '{title}' must be '<plugin>: <short problem>'")
    for name in REQUIRED:
        text = section(body, name)
        if text is None:
            raise BoardError(f"field-feedback: body is missing section ## {name}")
        if not text.strip():
            raise BoardError(f"field-feedback: section ## {name} is empty")
