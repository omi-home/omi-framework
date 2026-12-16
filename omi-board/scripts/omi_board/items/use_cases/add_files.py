from ..ports import Ports


def add_files(p: Ports, key, paths, reason, actor):
    """Add `paths` to the item's Files as `modify` rows with origin 'scope' (a test or doc file the squad
    added during a run). Paths already listed are skipped. One `files` history event records the reason.
    Returns the paths actually added."""
    item = p.items.get_item(key)
    added = p.items.add_files(item["id"], list(paths), "scope")
    if added:
        current = [row[1] for row in p.items.files_of(item["id"])]
        p.items.log_event(item["id"], actor, "files", ", ".join(current[:-len(added)]) or None,
                          f"{', '.join(current)} ({reason})" if reason else ", ".join(current))
    return added
