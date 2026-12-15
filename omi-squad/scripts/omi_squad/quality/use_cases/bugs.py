"""Bugs for FAIL rows: their Files from the feature's done tasks, one open bug per failed criterion."""
import re

from ..ports import Board


def _repo_of(board: Board, key: str) -> str:
    return board.show(key).get("repo") or ""


def _bug_files(board: Board, feature_key: str, row: dict | None = None) -> list[dict] | None:
    """Files for a FAIL bug: the done task under the feature whose Files match the row's files cell;
    else the union of the done tasks' Files; None when no done task has Files."""
    repo = _repo_of(board, feature_key)
    tasks = [i for i in board.call("list", "--repo", repo)
             if i.get("parent") == feature_key and i.get("kind") in ("task", "bug", "chore")
             and i.get("status") == "done" and i.get("files")]
    if not tasks:
        return None
    wanted = set()
    if row:
        wanted = {p.strip() for p in re.split(r"[,;]", row.get("files", "") or "") if p.strip()}
    if wanted:
        for task in tasks:
            paths = {f["path"] if isinstance(f, dict) else str(f) for f in task["files"]}
            if paths & wanted:
                return task["files"]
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


def _create_bug(board: Board, repo: str, row: dict, files: list[dict] | None) -> str | None:
    feature = row["id"].rsplit(".", 1)[0]
    title = f"Quality control {row['id']} failed"
    existing = _open_bug(board, repo, feature, title)
    if existing:
        return existing
    body = (f"## Observed\n\nCriterion {row['id']} failed: {row.get('expected_vs_seen') or row.get('evidence')}\n\n"
            f"## Expected\n\n{row.get('text', '')}\n\n## Repro\n\n1. Run the product as criteria.md describes.\n\n"
            f"## Where\n\n{repo}: {row.get('files', '')}\n")
    key = board.call("add", "bug", title, "--body", body, "--repo", repo, "--parent", feature)["key"]
    return key


def _sync_bug_files(board: Board, bug_key: str, files: list[dict]) -> None:
    """Set the bug's Files through the board CLI (`edit --file`), so it logs a `files` event, waits
    on the busy timeout, and drops repeated paths instead of breaking UNIQUE(item_id, path)."""
    board.call("edit", bug_key, *[x for f in files for x in ("--file", f"{f.get('action', 'modify')}:{f['path']}")])
