from ..ports import Ports


def match(p: Ports, key: str, limit: int = 3) -> list[dict]:
    """Open nit findings on the item's own files (same repo), oldest first; never risk or q, and never a finding
    whose text has an `outside Files:` marker (its fix needs a file outside the task's Files)."""
    item = p.items.get_item(key)
    rows = p.findings.matched(item["id"], item["repo_path"] or "", limit)
    return [p.findings.finding_dict(r) for r in rows]
