"""Whether a task body allows dropping tests, and the gate text for a net loss of tests (pure)."""
import re

ALLOWS_DROP = re.compile(r"(?m)^\s*\*\*Tests:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)")


def allows_drop(body: str | None) -> bool:
    return bool(ALLOWS_DROP.search(body or ""))


def refusal(counts: dict) -> str | None:
    removed, added = counts["removed"], counts["added"]
    asserts_removed, asserts_added = counts.get("asserts_removed", 0), counts.get("asserts_added", 0)
    duplicates = counts.get("duplicates") or []
    if removed <= added and asserts_removed <= asserts_added and not duplicates:
        return None
    if removed > added:
        lines = [f"The gate refused the change: it removes {removed} test definitions and adds {added}."]
        for f in counts.get("files", []):
            if f["removed"] > f["added"]:
                lines.append(f"- {f['path']}: -{f['removed']} +{f['added']}")
    else:
        lines = ["The gate refused the change:"]
    if asserts_removed > asserts_added:
        lines.append(f"It removes {asserts_removed} assertion lines and adds {asserts_added}.")
        for f in counts.get("files", []):
            if f.get("asserts_removed", 0) > f.get("asserts_added", 0):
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
