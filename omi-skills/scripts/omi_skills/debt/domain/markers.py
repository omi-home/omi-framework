"""The `shortcut:` marker: the comment pattern and how a hit becomes a ledger row."""
import re

COMMENT = r"(#|//|/[*]|--|<!--)"  # also valid as a git grep -E (POSIX ERE) pattern
CLOSERS = re.compile(r"\s*(?:\*/|-->)\s*$")
# git grep honours .gitignore; these are skipped even when not ignored (dependencies, not code).
DEPENDENCY_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}


def pattern(marker: str) -> re.Pattern:
    # The comment marker must start the line or follow a space: "--shortcut:" inside a string is not one.
    return re.compile(r"(?:^|\s)" + COMMENT + r" ?" + re.escape(marker) + r":\s*(?P<body>.*)", re.I)


def row(path: str, line: int, text: str, pat: re.Pattern) -> dict | None:
    """The ledger row of one hit; None for markdown, dependency folders and lines without the marker."""
    if path.lower().endswith((".md", ".markdown")) or set(path.split("/")) & DEPENDENCY_DIRS:
        return None
    m = pat.search(text)
    if not m:
        return None
    body = CLOSERS.sub("", m.group("body")).strip()
    # `shortcut: <ceiling>, <upgrade>`; a semicolon is accepted as the separator too.
    ceiling, upgrade = (re.split(r"[,;]", body, maxsplit=1) + [""])[:2]
    ceiling, upgrade = ceiling.strip().rstrip("."), upgrade.strip().rstrip(".")
    return {"path": path, "line": line, "ceiling": ceiling, "upgrade": upgrade, "no_trigger": not upgrade}
