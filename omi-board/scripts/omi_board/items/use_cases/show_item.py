from ..domain.readiness import waits_for as readiness


def get_item(p, key): return p.items.get_item(key)


def waits_for(p) -> dict[str, list[str]]:
    return readiness(p.items.readiness_rows())


def item_dict(p, row, full=False, waits=None):
    data = p.items.item_dict(row, full)
    data["waits_for"] = (waits if waits is not None else waits_for(p)).get(row["key"], [])
    return data
