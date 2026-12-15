"""File locks (all of an item's files or none).

Run inside transaction(): BEGIN IMMEDIATE makes check-then-insert atomic across processes.
"""
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def _event(p: Ports, item_id, actor, field, old, new):
    p.items.log_event(item_id, actor, field, old, new)


def lock(p: Ports, key: str, actor: str) -> list[str]:
    item = p.items.get_item(key)
    repo, paths = item["repo_path"] or "", p.coordination.items_files_of(item["id"])
    held = []
    for path in paths:
        holder = p.coordination.lock_holder(repo, path, item["id"])
        if holder:
            held.append(f"{path} ({holder})")
    if held:
        raise BoardError(f"locked: {', '.join(held)}")
    new = [path for path in paths if p.coordination.insert_lock(item["id"], repo, path)]
    if new:
        _event(p, item["id"], actor, "lock", None, ", ".join(new))
    return paths


def unlock(p: Ports, key: str, actor: str) -> list[str]:
    item = p.items.get_item(key)
    paths = p.coordination.locked_paths(item["id"])
    if paths:
        p.coordination.delete_locks(item["id"])
        _event(p, item["id"], actor, "lock", ", ".join(paths), None)
    return paths


def locks(p: Ports) -> list[dict]:
    return p.coordination.all_locks()
