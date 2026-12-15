from ..domain.catalog import KINDS, check_value
from ..domain.sections import missing_sections

def check_parent(p, kind, parent):
    parent_id = p.items.get_item(parent)["id"] if parent else None
    p.items.check_parent(kind, parent_id)

def add_item(p, prefix, kind, title, *, body="", priority="p2", risk=None, level=None, repo=None, parent=None, actor="main"):
    return p.items.add_item(prefix, kind, title, body=body, priority=priority, risk=risk, level=level, repo=repo, parent=parent, actor=actor)
