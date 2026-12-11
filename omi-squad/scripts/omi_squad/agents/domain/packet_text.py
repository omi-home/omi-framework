"""Packet text rules: plan sections and the design/findings lines of a task packet (pure)."""
import re
from pathlib import PurePosixPath

from ...shared.domain.errors import SquadError

SECTIONS = ("Global Constraints", "Review Focus")


def plan_sections(plan_text: str) -> dict[str, str]:
    found = {name: "" for name in SECTIONS}
    for name in SECTIONS:
        m = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |^---\s*$|^### |\Z)", plan_text, re.M | re.S)
        if m:
            found[name] = m.group(1).strip()
    return found


def _links(item: dict, kind: str) -> list[str]:
    return [link["target"] for link in item["links"] if link["kind"] == kind]


def design_paths(item: dict) -> list[str]:
    return _links(item, "design")


def design_feature(path: str) -> PurePosixPath:
    """docs/design/<feature> or docs/design/<feature>/<screen>.html -> docs/design/<feature>."""
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or parts[:2] != ("docs", "design"):
        raise SquadError(f"design path '{path}' is not under docs/design/<feature>/")
    return PurePosixPath(*parts[:3])


def _design_feature(path: str) -> PurePosixPath:
    return design_feature(path)


def _finding_line(f: dict) -> str:
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    where = "/".join(p for p in (f["repo"], f["file"]) if p)
    return f"- {f['key']} {where}:{lines} {f['severity']}: {f['text']}"
