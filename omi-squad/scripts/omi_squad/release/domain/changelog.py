"""A release's CHANGELOG section, grouped by Conventional Commit type, and the file text with it on top."""
from .versions import TYPE


def changelog(version: str, subjects: list[str], date: str) -> str:
    groups = {"Features": [], "Fixes": [], "Other": []}
    for subject in subjects:
        m = TYPE.match(subject)
        kind, text = (m.group(1), m.group(4)) if m else ("other", subject)
        if kind == "chore" and m.group(2) == "(release)":
            continue   # earlier release commits
        groups["Features" if kind == "feat" else "Fixes" if kind == "fix" else "Other"].append(text)
    out = [f"## {version} ({date})", ""]
    for title, entries in groups.items():
        if entries:
            out += [f"### {title}", "", *[f"- {e}" for e in entries], ""]
    return "\n".join(out)


def _prepend(notes: str, current: str | None) -> str:
    """The CHANGELOG text with `notes` on top of `current` (None: no CHANGELOG yet)."""
    return notes + "\n" + (current or "")
