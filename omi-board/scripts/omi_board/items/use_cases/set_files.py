from ..domain.catalog import FILE_ACTIONS, check_value
from ..ports import Ports


def set_files(p: Ports, key, files, actor, run_only=()):
    """`run_only`: the paths of `files` the item only runs; they are not locked."""
    item = p.items.get_item(key)
    wanted = []
    seen = set()
    for action, path in files:
        check_value("file action", action, FILE_ACTIONS)
        if path not in seen:
            seen.add(path)
            wanted.append((action, path))
    current = [tuple(row) for row in p.items.files_of(item["id"])]
    if current == [(action, path, int(path in run_only)) for action, path in wanted]:
        return False
    p.items.replace_files(item["id"], wanted, run_only)
    p.items.log_event(item["id"], actor, "files", ", ".join(path for _, path, _ in current) or None,
                      ", ".join(path for _, path in wanted) or None)
    return True
