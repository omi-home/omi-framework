from ..ports import Ports


def history(p: Ports, key):
    item = p.items.get_item(key)
    return [{"at": row["created_at"], "actor": row["actor"], "field": row["field"],
             "old": row["old_value"], "new": row["new_value"]} for row in p.items.history(item["id"])]
