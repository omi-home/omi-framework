"""Deleting cancelled items: every rule checked first, then one transaction takes each item with its record."""
from datetime import datetime, timezone

from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import stamp
from . import close_parent
from ..ports import Ports


def _walk(kids, key, targets):
    targets.add(key)
    queue = [key]
    for k in queue:
        for child in kids.get(k, ()):
            if child not in targets:
                targets.add(child)
                queue.append(child)


def _below(kids, key, targets):
    """How many items of the set sit at `key` and below it: a child always has fewer than its parent,
    so ordering by this count deletes deepest first, and a circle of parents still ends."""
    seen = {key}
    queue = [key]
    for k in queue:
        for child in kids.get(k, ()):
            if child in targets and child not in seen:
                seen.add(child)
                queue.append(child)
    return len(seen)


def check_delete(p: Ports, keys: list[str], children: bool) -> list:
    """The rows to delete, deepest first; or a BoardError naming every bad key.

    A child that was moved to Feedback is never part of the tree, and a key that was moved is refused.
    """
    errors = []
    named = {}
    for key in dict.fromkeys(keys):
        try:
            item = p.items.get_item(key)
        except BoardError as exc:
            errors.append(str(exc))
            continue
        if fb := p.items.moved_key(key):
            errors.append(f"{key} is now {fb}")
            continue
        named[key] = item
    rows = p.items.readiness_rows()
    by_key = {r["key"]: r for r in rows}
    kids = {}
    for r in rows:
        kids.setdefault(r["parent"], []).append(r["key"])
    targets = set(named)
    if children:
        for key in named:
            _walk(kids, key, targets)
    order = sorted(targets, key=lambda k: (_below(kids, k, targets), by_key[k]["number"]))
    items = {k: p.items.get_item(k) for k in order}
    for key, item in items.items():
        if item["status"] != "cancelled":
            errors.append(f"{key} is {item['status']}: only cancelled items are deleted")
    if not children:
        for key in named:
            if kids.get(key):
                errors.append(f"{key} has children: {', '.join(kids[key])}; add --children to delete them too")
    for key, item in items.items():
        ext = [d for d in p.items.dependent_keys(item["id"]) if d not in items]
        if ext:
            errors.append(f"{key}: cannot delete, {', '.join(ext)} depend on it")
        if blocker := p.items.delete_blocker(item["id"]):
            errors.append(f"{key}: cannot delete while {blocker}")
    if errors:
        raise BoardError("\n".join(errors))
    return [items[k] for k in order]


def delete_items(p: Ports, keys: list[str], children: bool, reason, actor: str) -> list[str]:
    if not (reason and str(reason).strip()):
        raise BoardError("delete needs a reason (--reason <text>)")
    # The write lock comes first, so nothing can change between the check and the erase; check_delete
    # opens no transaction of its own, and the command's --dry-run calls it alone (the next task).
    with p.items.transaction():
        ordered = check_delete(p, keys, children)
        ids = {row["id"] for row in ordered}
        # Every parent key is read before the first erase: an item gone earlier in the same
        # delete is still the parent of one that goes later, circle of parents included.
        parent_keys = {row["id"]: p.items.key_of(row["parent_item_id"]) for row in ordered}
        parents = {row["parent_item_id"] for row in ordered
                   if row["parent_item_id"] is not None and row["parent_item_id"] not in ids}
        for row in ordered:
            totals = p.items.run_totals(row["id"])
            p.deleted.add({
                "project_id": row["project_id"], "number": row["number"], "key": row["key"],
                "kind": row["kind"], "title": row["title"],
                "parent_key": parent_keys[row["id"]],
                "reason": str(reason).strip(), "actor": actor,
                "deleted_at": stamp(datetime.now(timezone.utc)),
                "runs": totals[0], "input_tokens": totals[1], "output_tokens": totals[2],
                "cache_read_tokens": totals[3], "cache_creation_tokens": totals[4], "cost_usd": totals[5],
            })
            p.deleted.erase(row["id"])
        for parent_id in sorted(parents):
            close_parent.sync_feature(p, parent_id)
    return [row["key"] for row in ordered]
