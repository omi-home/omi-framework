from .catalog import CLOSED_STATUSES, EPIC_CHILD_KINDS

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
            if row["kind"] in _PARENT_KINDS:
                open_children = [c for c in children.get(key, [])
                                 if by_key[c]["status"] not in CLOSED_STATUSES]
                waits = [of(c, seen | {key}) for c in open_children]
                if open_children and all(waits):
                    result = sorted({k for w in waits for k in w}, key=numbers.__getitem__)
            else:
                result = sorted({k for k in row["depends_on"]
                                 if k in by_key and by_key[k]["status"] != "done"},
                                key=numbers.__getitem__)
        cache[key] = result
        return result

    return {key: of(key, set()) for key in by_key}
