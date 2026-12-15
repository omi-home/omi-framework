"""Whether a task body allows dropping tests, and the gate text for a net loss of test definitions (pure)."""
import re

ALLOWS_DROP = re.compile(r"(?m)^\s*\*\*Tests:\*\*\s*may drop\s*\(\s*[^)\s<][^)]*\)")


def allows_drop(body: str | None) -> bool:
    return bool(ALLOWS_DROP.search(body or ""))


def refusal(counts: dict) -> str | None:
    removed, added = counts["removed"], counts["added"]
    if removed <= added:
        return None
    lines = [f"The gate refused the change: it removes {removed} test definitions and adds {added}."]
    for f in counts.get("files", []):
        if f["removed"] > f["added"]:
            lines.append(f"- {f['path']}: -{f['removed']} +{f['added']}")
    lines.append("Restore the tests at their new paths (a moved test keeps its assertions), "
                 "or ask main to allow it in the plan.")
    return "\n".join(lines)
