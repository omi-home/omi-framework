"""One violation per file for a net loss of tests, assertions, comments or `shortcut:` markers (pure)."""
from omi_lint.shared.domain.violation import Violation

_RESTORE = "restore them at their new place, or ask main to allow it in the plan"
_PUT_BACK = "put each back word for word at its new place, or ask main to allow it in the plan"


def _losses(rule: str, what: str, fix: str, rows: dict[str, dict], removed_key: str, added_key: str,
            excused: frozenset[str] = frozenset()) -> list[Violation]:
    """A violation for each file losing lines, when the change as a whole loses them."""
    removed = sum(r.get(removed_key, 0) for r in rows.values())
    added = sum(r.get(added_key, 0) for r in rows.values())
    # Each excused file's own net loss comes off the removed total; a net gain there still counts for the
    # others.
    removed -= sum(max(0, rows.get(x, {}).get(removed_key, 0) - rows.get(x, {}).get(added_key, 0))
                   for x in excused)
    if removed <= added:
        return []
    return [Violation(rule, path, None,
                      f"loses {r[removed_key] - r.get(added_key, 0)} {what} "
                      f"(-{r[removed_key]} +{r.get(added_key, 0)})", fix)
            for path, r in rows.items()
            if path not in excused and r.get(removed_key, 0) > r.get(added_key, 0)]


def lost_tests(files: list[dict], excused: frozenset[str]) -> list[Violation]:
    """`files` are the rows of `count_tests`. A net loss of test definitions is never excused."""
    rows = {f["path"]: f for f in files}
    found = (_losses("lost-tests", "test definitions", _RESTORE, rows, "removed", "added")
             + _losses("lost-asserts", "assertion lines", _RESTORE, rows,
                       "asserts_removed", "asserts_added", excused))
    return sorted(found, key=lambda v: v.path)


def lost_comments(counts: dict, excused: frozenset[str]) -> list[Violation]:
    """`counts` is the result of `count_comments`. `shortcut:` markers are never excused."""
    rows = counts.get("files", {})
    found = (_losses("lost-comments", "comment or docstring lines", _PUT_BACK, rows,
                     "comments_removed", "comments_added", excused)
             + _losses("lost-shortcuts", "shortcut: markers", _PUT_BACK, rows,
                       "shortcuts_removed", "shortcuts_added"))
    return sorted(found, key=lambda v: v.path)
