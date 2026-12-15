import re

from .catalog import KINDS, check_value

_SECTION = re.compile(r"^##\s+(.+?)\s*$", re.M)
_OPTIONAL = re.compile(r"\s*\(optional\)$", re.I)
_EPIC_TEMPLATE = """## Goal

<The outcome the features under this epic add up to.>

## Features (optional)

- <A feature, NFR or CR this epic groups; link them with `--parent`>.

## Done when

- [ ] <A check that shows the whole epic is done.>
"""
# shortcut: templates remain package data, until a template registry is needed.


def missing_sections(template_text_value: str, body: str) -> list[str]:
    have = {_OPTIONAL.sub("", heading).rstrip(":").strip().lower() for heading in _SECTION.findall(body)}
    return [heading for heading in _SECTION.findall(template_text_value)
            if not _OPTIONAL.search(heading) and heading.lower() not in have]
