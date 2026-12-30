"""The paths a report's `Ruling:` lines excuse: named whole, with at least one more word (pure)."""
import re

_COMMENT = "comment "


def _bodies(report: str) -> list[str]:
    """The text after `Ruling:` of each ruling line, the first after `Rulings: ` included."""
    bodies = []
    for text in report.splitlines():
        text = text.removeprefix("Rulings:").strip()
        if text.startswith("Ruling:"):
            bodies.append(text.removeprefix("Ruling:").strip())
    return bodies


def _names_with_reason(body: str, path: str) -> bool:
    """`body` names `path` whole, not inside a longer path, and has a word besides it."""
    m = re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-]|\.\w)", body)
    return m is not None and re.search(r"\w", body[:m.start()] + body[m.end():]) is not None


def scope_excused(report: str, paths: list[str]) -> set[str]:
    """The `paths` a `Ruling: <path> <reason>` line excuses; a comment ruling excuses no file."""
    bodies = [b for b in _bodies(report) if not b.startswith(_COMMENT)]
    return {p for p in paths if any(_names_with_reason(b, p) for b in bodies)}


def comments_excused(report: str, paths: list[str]) -> set[str]:
    """The `paths` whose removed comments a `Ruling: comment <path> <reason>` line excuses."""
    bodies = [b.removeprefix(_COMMENT) for b in _bodies(report) if b.startswith(_COMMENT)]
    return {p for p in paths if any(_names_with_reason(b, p) for b in bodies)}
