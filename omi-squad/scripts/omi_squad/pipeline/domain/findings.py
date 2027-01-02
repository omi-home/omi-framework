"""Review findings: the finding-line format reviewers write, and the names of the run files around them (pure)."""
import re

# The file group is omi-board's quick format (`[^\s:`]+`, optional): every line counted here is one the
# board's quick parser matches; a file-less `L1:` line counts too, but `finding add --from` refuses it
# without `--file`, so a file-less nit stops at `findings` instead of being recorded (see review.py).
FINDING = re.compile(r"^[-*]?\s*`?(?:([^\s:`]+):)?L(\d+)(?:-L?\d+)?(?:,\s*L\d+(?:-L?\d+)?)*: (?:🔴 |🟡 |🔵 |❓ )?(bug|risk|nit|q): ", re.M)
# A `Verdict: fix` line, with or without `**`: a review that says fix but has no countable finding line.
VERDICT_FIX = re.compile(r"^\s*[-*]?\s*\**verdict\**\s*:\s*\**\s*fix\b", re.I | re.M)
# A line that looks like a finding: `L<n>` and later on the line a bug, risk or q severity.
LOOKS_LIKE_FINDING = re.compile(r"L\d+.*: (?:🔴 |🟡 |🔵 |❓ )?(?:bug|risk|q): ")
# A re-review's "Previous findings" section restates old findings (often as fixed); it runs to the next `#` heading.
HEADING = re.compile(r"^\s*#+\s")
PREVIOUS = re.compile(r"^\s*(?:#+\s*|\*\*\s*)Previous findings", re.I)
KEEP = ("report.md", "review.md", "summary.md", "state.json", "acceptance.md", "criteria.md")

_CLOSED_WORD = r"(?:fixed|closed|answered)"
_CLOSED_START = re.compile(rf"^\s*[-*]*\s*{_CLOSED_WORD}\b", re.I)
_CLOSED_AFTER = re.compile(rf"(?:[—–→(\[:]| - )\s*{_CLOSED_WORD}\b", re.I)
_CLOSED_END = re.compile(
    rf"(?:(?: — | – | - | → )\s*{_CLOSED_WORD}\b|\(\s*{_CLOSED_WORD}\s*\)"
    rf"|\(\s*fixed\s+in\s+[0-9a-f]{{6,40}}\s*\))"
    r"[\s.!?,;:)*\]'\"]*$", re.I)
_PARTLY = r"(?:not\s+fully|partly|partially)"
_OPEN_END = re.compile(
    rf"\b(?:(?:not\s+yet|not|never|{_PARTLY})\s+{_CLOSED_WORD}|still\s+open)\b[\s.!?,;:)*\]'\"]*$", re.I)
_NOT_CLOSED = re.compile(
    rf"\b(?:(?:not\s+yet|not|never|{_PARTLY})\s+(?:fixed|closed|answered)|still\s+open)\b", re.I)
_CLOSED_LAST = re.compile(rf"\b{_CLOSED_WORD}[\s.!?,;:)*\]'\"]*$", re.I)


def _closed(line: str) -> bool:
    """True when a line marks a finding as fixed, closed or answered rather than still open."""
    found = FINDING.match(line)
    tail = line[found.end():] if found else line
    if _OPEN_END.search(line):
        return False
    if _CLOSED_END.search(tail):
        return True
    return (not _NOT_CLOSED.search(line)
            and bool(_CLOSED_START.match(line) or _CLOSED_AFTER.search(tail) or _CLOSED_LAST.search(tail)))


def new_findings(text: str, previous: str = "") -> list[tuple[str, str]]:
    """Each finding line `has_findings` counts: `(severity, line stripped)`, in order. A line inside the
    "Previous findings" section (its heading to the next `#` heading) whose file and start line match a
    finding of the previous review, or that is closed, does not count."""
    old = {(m.group(1), m.group(2)) for m in FINDING.finditer(previous)}
    found_lines = []
    inside = False
    for line in text.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        found = FINDING.match(line)
        if found and not (inside and (found.groups()[:2] in old or _closed(line))):
            found_lines.append((found.group(3), line.strip()))
    return found_lines


def repeated_files(text: str, previous: str = "") -> list[str]:
    """Sorted files with a bug or risk among `new_findings(text, previous)` that also have one among
    `new_findings(previous)`. A finding line without a file counts for none."""
    def files(lines: list[tuple[str, str]]) -> set[str]:
        found = set()
        for severity, line in lines:
            if "outside Files:" in line:
                continue
            if severity in ("bug", "risk") and (m := FINDING.match(line)) and m.group(1):
                found.add(m.group(1))
        return found
    return sorted(files(new_findings(text, previous)) & files(new_findings(previous)))


def has_findings(text: str, previous: str = "") -> bool:
    """A finding line, except one inside the "Previous findings" section (its heading to the next `#` heading)
    whose file and start line match a finding of the previous review, or that is closed."""
    return bool(new_findings(text, previous))


def unread_verdict(text: str, previous: str = "") -> bool:
    """True when the review holds something `new_findings` did not read, so the run must stop at `findings`:
    a line outside the "Previous findings" section that looks like a finding (`L<n>` and later `: bug: `,
    `: risk: ` or `: q: `) but `FINDING` does not match, even beside counted nits; or a `Verdict: fix` line
    with nothing counted. A nit-only review without such a line is read, whatever its verdict says."""
    inside = False
    for line in text.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        if not inside and LOOKS_LIKE_FINDING.search(line) and not FINDING.match(line):
            return True
    return bool(VERDICT_FIX.search(text)) and not new_findings(text, previous)


def _numbered(existing, prefix: str) -> str:
    """The first `<prefix>-<n>.md` not among `existing` (the names already in the run folder)."""
    n = 1
    while f"{prefix}-{n}.md" in existing:
        n += 1
    return f"{prefix}-{n}.md"


def _slug(path: str) -> str:
    return path.replace("/", "--") or "root"
