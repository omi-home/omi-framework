"""Whether a task body allows dropping tests, and the gate text for a net loss of tests (pure)."""
import re

ALLOWS_DROP = re.compile(r"(?m)^\s*\*\*Tests:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)")


def allows_drop(body: str | None) -> bool:
    return bool(ALLOWS_DROP.search(body or ""))


def refusal(counts: dict, excused: frozenset[str] = frozenset()) -> str | None:
    removed, added = counts["removed"], counts["added"]
    asserts_removed, asserts_added = counts.get("asserts_removed", 0), counts.get("asserts_added", 0)
    duplicates = counts.get("duplicates") or []
    files = counts.get("files", [])
    # Each excused file's own net assertion loss comes off the asserts removed total; a net gain there still
    # counts for the others. A net loss of test definitions and duplicates are never excused.
    by_path = {f["path"]: f for f in files}
    excused_loss = sum(max(0, by_path.get(x, {}).get("asserts_removed", 0)
                           - by_path.get(x, {}).get("asserts_added", 0)) for x in excused)
    asserts_removed = max(asserts_added, asserts_removed - excused_loss)
    if removed <= added and asserts_removed <= asserts_added and not duplicates:
        return None
    if removed > added:
        lines = [f"The gate refused the change: it removes {removed} test definitions and adds {added}."]
        for f in files:
            if f["removed"] > f["added"]:
                lines.append(f"- {f['path']}: -{f['removed']} +{f['added']}")
    else:
        lines = ["The gate refused the change:"]
    if asserts_removed > asserts_added:
        lines.append(f"It removes {asserts_removed} assertion lines and adds {asserts_added}.")
        for f in files:
            if f["path"] not in excused and f.get("asserts_removed", 0) > f.get("asserts_added", 0):
                lines.append(f"- {f['path']}: -{f['asserts_removed']} +{f['asserts_added']}")
    for d in duplicates:
        lines.append(f"- {d['path']}: {d['test']} duplicates {d['copy_of']}")
    if duplicates:
        lines.append("Remove or change each duplicate test.")
    lines.append("Restore the tests at their new paths (a moved test keeps its assertions), "
                 "or ask main to allow it in the plan.")
    return "\n".join(lines)


def hidden_refusal(hidden: list[dict]) -> str | None:
    if not hidden:
        return None
    return "\n".join(["The gate refused the change: pytest cannot collect these tests:",
                      *(f"- {h['path']}:L{h['line']}: {h['test']}" for h in hidden),
                      "Move each to module level or into a test class, and commit."])
