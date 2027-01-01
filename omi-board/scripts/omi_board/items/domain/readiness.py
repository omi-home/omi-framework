from .catalog import CLOSED_STATUSES, EPIC_CHILD_KINDS, TASK_KINDS
from .groups import half_done

_PARENT_KINDS = EPIC_CHILD_KINDS + ("epic",)


def waits_for(items: list[dict]) -> dict[str, list[str]]:
    by_key = {r["key"]: r for r in items}
    numbers = {r["key"]: r["number"] for r in items}
    children = {}
    for r in items:
        if r["parent"] in by_key:
            children.setdefault(r["parent"], []).append(r["key"])
    cache = {}

    def of(key, seen):
        if key in cache:
            return cache[key]
        if key in seen:
            return []
        row = by_key[key]
        result = []
        if row["status"] == "todo":
            own = {k for k in row["depends_on"] if k in by_key and by_key[k]["status"] != "done"}
            parent = by_key.get(row["parent"]) if row["parent"] else None
            if parent is not None and parent["kind"] in TASK_KINDS:
                group = {k for k in parent["depends_on"] if k in by_key and by_key[k]["status"] != "done"}
                if half_done(parent["stage"]):
                    group.add(parent["key"])
                result = sorted(own | group, key=numbers.__getitem__)
            else:
                open_children = [c for c in children.get(key, [])
                                 if by_key[c]["status"] not in CLOSED_STATUSES]
                if row["kind"] in _PARENT_KINDS or (row["kind"] in TASK_KINDS and open_children):
                    waits = [of(c, seen | {key}) for c in open_children]
                    if open_children and all(waits):
                        result = sorted({k for w in waits for k in w}, key=numbers.__getitem__)
                else:
                    result = sorted(own, key=numbers.__getitem__)
        cache[key] = result
        return result

    return {key: of(key, set()) for key in by_key}
