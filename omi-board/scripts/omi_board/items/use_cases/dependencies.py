from ..domain.catalog import TASK_KINDS
from ..domain.cycles import cycle_path
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def check_cycle(p: Ports, item_id: int, depends_on_id: int, moved=None, group_id=None) -> None:
    depends_of = (lambda node: p.items.waiting_on(node, moved)) if moved else p.items.waiting_on
    path = cycle_path(item_id, depends_on_id, depends_of)
    if path:
        if group_id is not None:
            path = [group_id] + path[1:] + [group_id]
        raise BoardError("dependency cycle: " + " -> ".join(p.items.key_of(i) for i in path))


def add_dependency(p: Ports, key, depends_on_key, actor):
    item = p.items.get_item(key)
    other = p.items.get_item(depends_on_key)
    if item["id"] == other["id"]:
        raise BoardError(f"{key} cannot depend on itself")
    check_cycle(p, item["id"], other["id"])
    if item["kind"] in TASK_KINDS:
        for child_key in p.items.item_dict(item)["sub_tasks"]:
            check_cycle(p, p.items.get_item(child_key)["id"], other["id"], group_id=item["id"])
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
