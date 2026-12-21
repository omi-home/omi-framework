from ..domain.named_paths import named_paths
from ..ports import Ports


def match(p: Ports, key: str, limit: int = 3) -> list[dict]:
    """Open nit findings on the item's own files (same repo), oldest first; never risk or q, never a finding
    whose text has an `outside Files:` marker (its fix needs a file outside the task's Files), and never one
    whose text names a file that is neither its own file nor in the item's Files. The limit counts after that."""
    item = p.items.get_item(key)
    files = set(p.findings.item_files(item["id"]))
    rows = [r for r in p.findings.matched(item["id"], item["repo_path"])
            if all(n == r["file_path"] or n in files for n in named_paths(r["text"]))]
    return [p.findings.finding_dict(r) for r in rows[:limit]]
