"""Packet text rules: plan sections, the project constraints, the design/findings lines of a task packet (pure)."""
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



_HEADING = re.compile(r"^(\s{0,3})(#{1,6})((?:\s+.*)?)$")
_FENCE = re.compile(r"^(`{3,}(?=[^`]*$)|~{3,})")


def project_constraints(text: str) -> str:
    """The constraints file's text ready for a level-2 packet section: BOM dropped, CRLF/CR -> LF, and headings
    pushed down so the highest is level 3 (never below 6), the same shift for all. Lines inside a fenced code
    block (three or more backticks or tildes) do not change."""
    text = text.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    # first pass: learn the fence state per line and the highest heading outside a fence
    states: list[bool] = []
    highest: int | None = None
    fence: str | None = None
    for line in lines:
        stripped = line.lstrip()
        if fence is None:
            m = _FENCE.match(stripped)
            h = _HEADING.match(line)
            if m:
                fence = m.group(1)
                states.append(True)
                continue
            states.append(False)
            if h:
                level = len(h.group(2))
                highest = level if highest is None else min(highest, level)
        else:
            states.append(True)
            close = re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}\\s*", stripped)
            if close:
                fence = None
    shift = 0 if highest is None or highest >= 3 else 3 - highest
    out = []
    for line, fenced in zip(lines, states):
        if fenced or not shift:
            out.append(line)
            continue
        m = _HEADING.match(line)
        if not m:
            out.append(line)
            continue
        indent, marks, rest = m.groups()
        out.append(indent + "#" * min(6, len(marks) + shift) + rest)
    return "\n".join(out)


def _finding_line(f: dict) -> str:
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    where = "/".join(p for p in (f["repo"], f["file"]) if p)
    return f"- {f['key']} {where}:{lines} {f['severity']}: {f['text']}"
