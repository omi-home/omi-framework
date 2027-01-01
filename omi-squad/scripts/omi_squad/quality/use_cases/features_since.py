"""Features to check: features in review or in QC, and done ones with a task merged after the release tag that would contain it."""
from ..ports import Ports
from ...shared.domain.kinds import owner_of
from ...shared.domain.squad import Squad


def _released(p: Ports, host, units, sha: str, before_sha) -> bool:
    if units is None:
        tag = p.release.last_tag(host, "v*")
        return bool(tag and p.git.before(host, sha, tag))
    touched = p.git.touched_folders(host, sha, units, before_sha)
    # Released only when every touched unit's tag contains it (a merge shipping both
    # plugins stays listed until both have tagged it); a root-only merge (no folder
    # touched) is released by any unit tag that contains it.
    touched_units = [u for u in units if u["folder"] in touched]
    if not touched_units:
        return any(u["last"] and p.git.before(host, sha, u["last"]) for u in units)
    return all(u["last"] and p.git.before(host, sha, u["last"]) for u in touched_units)


def unreleased_tasks(p: Ports, sq: Squad, repo: str) -> list[dict]:
    """Done task/bug/chore items with a merge sha not in the relevant release tag."""
    host = sq.root / repo
    items = p.board.call("list", "--status", "done", "--repo", repo)
    units = p.release.plugins(host)
    result = []
    for task in items:
        if task.get("kind") not in ("task", "bug", "chore") or task.get("status") != "done":
            continue
        sha, before_sha = p.state.merge_sha(task["key"])
        if sha and not _released(p, host, units, sha, before_sha):
            result.append(task)
    return result


def features_since(p: Ports, repo: str, unreleased: list[dict]) -> list[dict]:
    """Return feature-like items in review or in QC, and done ones that own a task in `unreleased`,
    directly or through a group (the `unreleased_tasks` list of the caller): a merged task commit
    after the relevant release tag.

    On a marketplace repo a merge counts as released only in the tag of a unit whose folder it
    touched: another unit's later tag must not release it."""
    items = p.board.call("list", "--repo", repo)
    by_key = {i["key"]: i for i in items}
    parents = {owner_of(task, by_key) for task in unreleased}
    return [item for item in items if item.get("kind") in ("feature", "nfr", "change")
            and (item.get("status") in ("in_review", "in_qc")
                 or item.get("status") == "done" and item["key"] in parents)]
