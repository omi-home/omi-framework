"""Review findings: the finding-line format reviewers write, and the names of the run files around them (pure)."""
import re

FINDING = re.compile(r"^[-*]?\s*`?(\S+):L(\d+)(?:-L?\d+)?: (?:🔴 |🟡 |🔵 |❓ )?(?:bug|risk|nit|q): ", re.M)
# A re-review's "Previous findings" section restates old findings (often as fixed); it runs to the next `#` heading.
HEADING = re.compile(r"^\s*#+\s")
PREVIOUS = re.compile(r"^\s*(?:#+\s*|\*\*\s*)Previous findings", re.I)
KEEP = ("report.md", "review.md", "summary.md", "state.json", "acceptance.md", "criteria.md")


def has_findings(text: str, previous: str = "") -> bool:
    """A finding line, except one inside the "Previous findings" section (its heading to the next `#` heading)
    whose file and start line match a finding of the previous review."""
    old = {m.groups() for m in FINDING.finditer(previous)}
    inside = False
    for line in text.splitlines():
        if HEADING.match(line) or PREVIOUS.match(line):
            inside = bool(PREVIOUS.match(line))
        found = FINDING.match(line)
        if found and not (inside and found.groups() in old):
            return True
    return False


def _numbered(existing, prefix: str) -> str:
    """The first `<prefix>-<n>.md` not among `existing` (the names already in the run folder)."""
    n = 1
    while f"{prefix}-{n}.md" in existing:
        n += 1
    return f"{prefix}-{n}.md"


def _slug(path: str) -> str:
    return path.replace("/", "--") or "root"
