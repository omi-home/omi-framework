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
_UNDERLINE = re.compile(r"^([ ]{0,3})(=+|-+)[ ]*$")
_NOT_SETEXT = re.compile(r"^(?:\s*$|\t|^\s{4,}|\s{0,3}(?:[-*+]|\d+[.)])\s|\s{0,3}>|\s*\|"
                         r"|#{1,6}(?:\s|$)|(?:=+|-+|(?:\*\*\*+|___+))\s*$)")
_PARA_START = re.compile(r"^(?:\s{0,3}(?:[-*+]|\d+[.)])\s|\s{0,3}>)")
_BREAK = re.compile(r"^\s{0,3}(?:=+|-+|\*{3,}|_{3,})\s*$")


def _in_list_or_quote(lines: list[str], states: list[bool], found: dict, end: int) -> bool:
    """Whether the paragraph ending at `end` (exclusive) sits in a list item or a quote: walk back from
    the line above, one line at a time — a list item or quote line decides True at once, a blank, fenced,
    heading or break-only line decides False, anything else keeps walking to the start of the file."""
    for i in range(end - 1, -1, -1):
        if _PARA_START.match(lines[i]):
            return True
        if states[i] or i in found or not lines[i].strip() or _BREAK.match(lines[i]):
            return False
    return False


def _headings(lines: list[str], states: list[bool]) -> dict[int, tuple[int, int, str] | None]:
    """Headings outside fences, keyed by line index: (indent, level, rest); setext headings become `#` or `##` lines."""
    found: dict[int, tuple[int, int, str]] = {}
    for i, (line, fenced) in enumerate(zip(lines, states)):
        if fenced:
            continue
        m = _HEADING.match(line)
        if m:
            indent, marks, rest = m.groups()
            found[i] = (len(indent), len(marks), rest)
        elif (i > 0 and (i - 1) not in found and not states[i - 1]
              and not _NOT_SETEXT.match(lines[i - 1])
              and not _in_list_or_quote(lines, states, found, i)):
            u = _UNDERLINE.match(line)
            if u:
                found[i - 1] = (len(u.group(1)), 1 if u.group(2)[0] == "=" else 2,
                                " " + lines[i - 1].strip())
                found[i] = None
    return found


def project_constraints(text: str) -> str:
    """The constraints file's text ready for a level-2 packet section: BOM dropped, CRLF/CR -> LF, and headings
    pushed down so the highest is level 3 (never below 6), the same shift for all. Lines inside a fenced code
    block (three or more backticks or tildes) do not change."""
    text = text.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    # first pass: learn the fence state per line and the highest heading outside a fence
    states: list[bool] = []
    fence: str | None = None
    for line in lines:
        stripped = line.lstrip()
        if fence is None:
            m = _FENCE.match(stripped)
            if m:
                fence = m.group(1)
                states.append(True)
                continue
            states.append(False)
        else:
            states.append(True)
            close = re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}\\s*", stripped)
            if close:
                fence = None
    found = _headings(lines, states)
    headings = {i: h for i, h in found.items() if h is not None}
    highest = min((h[1] for h in headings.values()), default=None)
    shift = 0 if highest is None or highest >= 3 else 3 - highest
    out = list(lines)
    for i, h in found.items():
        if h is None:
            out[i] = None   # the underline of a setext heading, replaced by its heading line
    if shift:
        for i, (indent, level, rest) in headings.items():
            out[i] = " " * indent + "#" * min(6, level + shift) + rest
    return "\n".join(l for l in out if l is not None)


def _finding_line(f: dict) -> str:
    lines = f"L{f['line_start']}" + (f"-{f['line_end']}" if f["line_end"] else "")
    where = "/".join(p for p in (f["repo"], f["file"]) if p)
    return f"- {f['key']} {where}:{lines} {f['severity']}: {f['text']}"
