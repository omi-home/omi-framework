"""Features to check: done features with a task merged after the release tag that would contain it."""
from pathlib import Path

from ..ports import Ports
from ...shared.domain.squad import Squad


def features_since(p: Ports, sq: Squad, repo: str) -> list[dict]:
    """Return done feature-like items with a merged task commit after the relevant release tag.

    On a marketplace repo a merge counts as released only in the tag of a unit whose folder it
    touched: another unit's later tag must not release it."""
    root = Path(sq.root)
    host = root / repo
    items = p.board.call("list", "--status", "done", "--repo", repo)
    features = [item for item in items if item.get("kind") in ("feature", "nfr", "change")
                and item.get("status") == "done"]
    tasks = [item for item in items if item.get("kind") in ("task", "bug", "chore")
             and item.get("status") == "done"]
    units = p.release.plugins(host)
    result = []
    for feature in features:
        linked_tasks = [task for task in tasks if task.get("parent") == feature["key"]]
        for task in linked_tasks:
            sha, before_sha = p.reports.merge_sha(task["key"])
            if not sha:
                continue
            if units is None:
                tag = p.release.last_tag(host, "v*")
                if tag and p.reports.before(host, sha, tag):
                    continue
                result.append(feature)
                break
            touched = p.reports.touched_folders(host, sha, units, before_sha)
            # Released only when every touched unit's tag contains it (a merge shipping both
            # plugins stays listed until both have tagged it); a root-only merge (no folder
            # touched) is released by any unit tag that contains it.
            touched_units = [u for u in units if u["folder"] in touched]
            released = (any(u["last"] and p.reports.before(host, sha, u["last"]) for u in units) if not touched_units
                        else all(u["last"] and p.reports.before(host, sha, u["last"]) for u in touched_units))
            if not released:
                result.append(feature)
                break
    return result
