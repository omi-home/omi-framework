import re
from pathlib import Path

from .catalog import KINDS, check_value

_SECTION = re.compile(r"^##\s+(.+?)\s*$", re.M)
_OPTIONAL = re.compile(r"\s*\(optional\)$", re.I)
_EPIC_TEMPLATE = """## Goal

<The outcome the features under this epic add up to.>

## Features (optional)

- <A feature, NFR or CR this epic groups; link them with `--parent`.>

## Done when

- [ ] <A check that shows the whole epic is done.>
"""

def template_text(kind: str, root: Path | None = None) -> str:
    check_value("kind", kind, KINDS)
    if kind == "epic":
        return _EPIC_TEMPLATE
    base = root or Path(__file__).resolve().parents[2]
    return (base / "templates" / f"{kind}.md").read_text(encoding="utf-8")

def missing_sections(template_text_value: str, body: str) -> list[str]:
    have = {_OPTIONAL.sub("", h).rstrip(":").strip().lower() for h in _SECTION.findall(body)}
    return [h for h in _SECTION.findall(template_text_value) if not _OPTIONAL.search(h) and h.lower() not in have]
