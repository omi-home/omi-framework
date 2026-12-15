from ..ports import Ports


def add_label(p: Ports, key, label, actor):
    item = p.items.get_item(key)
    changed = p.items.add_label(item["id"], label, False)
    if changed:
        p.items.log_event(item["id"], actor, "label", None, label)
    return changed


def remove_label(p: Ports, key, label, actor):
    item = p.items.get_item(key)
    changed = p.items.add_label(item["id"], label, True)
    if changed:
        p.items.log_event(item["id"], actor, "label", label, None)
    return changed
