"""Bugs for FAIL rows: their Files from the feature's done tasks, one open bug per failed criterion."""
import re

from ...shared.domain.kinds import is_group, owner_of
from ..ports import Board


def _repo_of(board: Board, key: str) -> str:
    return board.show(key).get("repo") or ""


def bug_files(board: Board, feature_key: str, row: dict | None = None) -> list[dict] | None:
    """Files for a FAIL bug: the done task under the feature owning the most paths found in the row's files cell (the later on a tie);
    else the union of the done tasks' Files; None when no done task has Files."""
    repo = _repo_of(board, feature_key)
    items = board.call("list", "--repo", repo)
    by_key = {i["key"]: i for i in items}
    tasks = [i for i in items
             if not is_group(i) and owner_of(i, by_key) == feature_key
             and i.get("kind") in ("task", "bug", "chore")
             and i.get("status") == "done" and i.get("files")]
    if not tasks:
        return None
    cell = (row or {}).get("files", "") or ""
    tokens = {t.rstrip(".,") for t in re.findall(r"[\w./-]+", cell)}
    best, best_count = None, 0
    for task in tasks:
        paths = {f["path"] if isinstance(f, dict) else str(f) for f in task["files"]}
        count = sum(1 for p in paths if any(t == p or t.endswith("/" + p) for t in tokens))
        if count and count >= best_count:
            best, best_count = task, count
    if best:
        return best["files"]
    seen, union = set(), []
    for task in tasks:
        for f in task["files"]:
            path = f["path"] if isinstance(f, dict) else str(f)
            if path not in seen:
                seen.add(path)
                union.append(f if isinstance(f, dict) else {"path": path, "action": "modify"})
    return union or None


def _open_bug(board: Board, repo: str, feature: str, title: str) -> str | None:
    """An open (not done) bug with this title under the feature, if one exists (F9: reuse, do not duplicate)."""
    for item in board.call("list", "--repo", repo):
        if item.get("kind") == "bug" and item.get("title") == title and item.get("parent") == feature \
                and item.get("status") not in ("done", "cancelled"):
            return item["key"]
    return None


def bug_title(criterion_id: str) -> str:
    return f"Quality control {criterion_id} failed"


def open_qc_bugs(board: Board, repo: str) -> list[str]:
    """Keys of the open (not done, not cancelled) bugs `create_bug` filed: the title is exactly
    `bug_title(<id without spaces>)`, so a hand-filed "Quality control run is slow and failed" does not count."""
    head, _, tail = bug_title("\0").partition("\0")
    keys = []
    for item in board.call("list", "--repo", repo):
        title = item.get("title", "")
        crit = title[len(head):len(title) - len(tail)]
        if item.get("kind") == "bug" and title.startswith(head) and title.endswith(tail) \
                and crit and not any(c.isspace() for c in crit) and item.get("status") not in ("done", "cancelled"):
            keys.append(item["key"])
    return keys


def create_bug(board: Board, repo: str, row: dict, files: list[dict] | None) -> str | None:
    feature = row["id"].rsplit(".", 1)[0]
    title = bug_title(row["id"])
    existing = _open_bug(board, repo, feature, title)
    if existing:
        return existing
    body = (f"## Observed\n\nCriterion {row['id']} failed: {row.get('expected_vs_seen') or row.get('evidence')}\n\n"
            f"## Expected\n\n{row.get('text', '')}\n\n## Repro\n\n1. Run the product as criteria.md describes.\n\n"
            f"## Where\n\n{repo}: {row.get('files', '')}\n")
    key = board.call("add", "bug", title, "--body", body, "--repo", repo, "--parent", feature)["key"]
    return key


def sync_bug_files(board: Board, bug_key: str, files: list[dict]) -> None:
    """Set the bug's Files through the board CLI (`edit --file`), so it logs a `files` event, waits
    on the busy timeout, and drops repeated paths instead of breaking UNIQUE(item_id, path)."""
    board.call("edit", bug_key, *[x for f in files for x in ("--file", f"{f.get('action', 'modify')}:{f['path']}")])
