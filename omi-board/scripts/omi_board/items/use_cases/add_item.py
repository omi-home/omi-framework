from ..ports import Ports


def add_item(p: Ports, prefix, kind, title, *, body="", priority="p2", risk=None, level=None, repo=None, parent=None, actor="main"):
    return p.items.add_item(prefix, kind, title, body=body, priority=priority, risk=risk, level=level, repo=repo, parent=parent, actor=actor)
