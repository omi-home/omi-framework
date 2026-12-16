from ..domain.catalog import FILE_ACTIONS, check_value
from ..ports import Ports


def set_files(p: Ports, key, files, actor):
    item = p.items.get_item(key)
    wanted = []
    seen = set()
    for action, path in files:
        check_value("file action", action, FILE_ACTIONS)
        if path not in seen:
            seen.add(path)
            wanted.append((action, path))
    current = [(row[0], row[1]) for row in p.items.files_of(item["id"])]
    if current == wanted:
        return False
    p.items.replace_files(item["id"], wanted)
    p.items.log_event(item["id"], actor, "files", ", ".join(path for _, path in current) or None,
                      ", ".join(path for _, path in wanted) or None)
    return True
