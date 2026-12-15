def add_dependency(p, key, depends_on_key, actor): return p.items.dependency(key, depends_on_key, actor)
def remove_dependency(p, key, depends_on_key, actor): return p.items.dependency(key, depends_on_key, actor, remove=True)
