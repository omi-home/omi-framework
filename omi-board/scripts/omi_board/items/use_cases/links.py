def add_link(p, key, kind, target, actor): return p.items.link(key, kind, target, actor)
def remove_link(p, key, kind, target, actor): return p.items.link(key, kind, target, actor, remove=True)
