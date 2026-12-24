"""Whether a task body allows dropping comments, and the gate text for a net loss of comments (pure)."""
import re

ALLOWS_DROP = re.compile(r"(?m)^\s*\*\*Comments:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)")


def allows_drop(body: str | None) -> bool:
    return bool(ALLOWS_DROP.search(body or ""))


def refusal(counts: dict, excused: frozenset[str] = frozenset()) -> str | None:
    removed, added = counts.get("comments_removed", 0), counts.get("comments_added", 0)
    shortcuts_removed, shortcuts_added = counts.get("shortcuts_removed", 0), counts.get("shortcuts_added", 0)
    comment_files = counts.get("comment_files") or {}
    # Each excused file's own net loss comes off the removed total; a net gain there still counts for the
    # others. `shortcut:` markers are never excused.
    excused_loss = sum(max(0, comment_files.get(x, {}).get("comments_removed", 0)
                           - comment_files.get(x, {}).get("comments_added", 0)) for x in excused)
    removed = max(added, removed - excused_loss)
    if removed <= added and shortcuts_removed <= shortcuts_added:
        return None
    lines = ["The gate refused the change:"]
    if removed > added:
        lines[0] += f" it removes {removed} comment or docstring lines and adds {added}."
        for path, f in comment_files.items():
            if path not in excused and f["comments_removed"] > f["comments_added"]:
                lines.append(f"- {path}: -{f['comments_removed']} +{f['comments_added']}")
    if shortcuts_removed > shortcuts_added:
        lines.append(f"It removes {shortcuts_removed} shortcut: marker{'s' if shortcuts_removed != 1 else ''} "
                     f"and adds {shortcuts_added}.")
    lines.append("Put each comment back word for word at its new place, or ask main to allow it in the plan.")
    return "\n".join(lines)
