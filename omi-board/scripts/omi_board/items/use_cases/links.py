from ..domain.catalog import LINK_KINDS, check_value
from ..ports import Ports


def add_link(p: Ports, key, kind, target, actor):
    check_value("link kind", kind, LINK_KINDS)
    item = p.items.get_item(key)
    changed = p.items.add_link(item["id"], kind, target, False)
    if changed:
        p.items.log_event(item["id"], actor, "link", None, f"{kind}:{target}")
    return changed


def remove_link(p: Ports, key, kind, target, actor):
    check_value("link kind", kind, LINK_KINDS)
    item = p.items.get_item(key)
    changed = p.items.add_link(item["id"], kind, target, True)
    if changed:
        p.items.log_event(item["id"], actor, "link", f"{kind}:{target}", None)
    return changed
