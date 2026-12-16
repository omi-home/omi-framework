from ..domain.cycles import cycle_path
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def add_dependency(p: Ports, key, depends_on_key, actor):
    item = p.items.get_item(key)
    other = p.items.get_item(depends_on_key)
    if item["id"] == other["id"]:
        raise BoardError(f"{key} cannot depend on itself")
    path = cycle_path(item["id"], other["id"], p.items.dependencies)
    if path:
        raise BoardError("dependency cycle: " + " -> ".join(p.items.key_of(item_id) for item_id in path))
    changed = p.items.add_dependency(item["id"], other["id"], False)
    if changed:
        p.items.log_event(item["id"], actor, "depends_on", None, depends_on_key)
    return changed


def remove_dependency(p: Ports, key, depends_on_key, actor):
    item = p.items.get_item(key)
    other = p.items.get_item(depends_on_key)
    changed = p.items.add_dependency(item["id"], other["id"], True)
    if changed:
        p.items.log_event(item["id"], actor, "depends_on", depends_on_key, None)
    return changed
