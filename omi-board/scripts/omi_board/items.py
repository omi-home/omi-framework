"""Work items: create, read, change fields (one item_events row per change), list, history.

Callers run these inside store.transaction(): the next number is read under the write lock.
"""
from .store import BoardError, update_row

KINDS = ("feature", "task", "bug", "chore")
STATUSES = ("todo", "in_progress", "in_review", "done", "blocked")
STAGES = ("ready", "running", "gate", "review", "merging", "done", "fixing")
PRIORITIES = ("p0", "p1", "p2", "p3")
RISKS = ("low", "high")
STAGE_STATUS = {"ready": "todo", "running": "in_progress", "fixing": "in_progress", "gate": "in_review",
                "review": "in_review", "merging": "in_review", "done": "done"}

# CLI field name -> (column, allowed values or None for free text). parent/milestone hold keys/names, resolved below.
_FIELDS = {
    "title": ("title", None), "body": ("body", None), "priority": ("priority", PRIORITIES),
    "risk": ("risk", RISKS), "estimate": ("estimate", None), "repo": ("repo_path", None),
    "assignee": ("assignee", None), "status": ("status", STATUSES), "stage": ("stage", STAGES),
    "parent": ("parent_item_id", None), "milestone": ("milestone_id", None),
}
_NOT_NULL = {"title", "body", "priority", "status"}


def check_value(field: str, value, allowed) -> None:
    if value is not None and allowed and value not in allowed:
        raise BoardError(f"{field} '{value}' must be one of {'|'.join(allowed)}")


def get_item(conn, key: str):
    row = conn.execute("SELECT * FROM items WHERE key=?", (key,)).fetchone()
    if row is None:
        raise BoardError(f"unknown item {key}")
    return row


def log_event(conn, item_id: int, actor: str, field: str, old, new) -> None:
    conn.execute("INSERT INTO item_events(item_id, actor, field, old_value, new_value) VALUES (?,?,?,?,?)",
                 (item_id, actor, field, old, new))


def _key_of(conn, item_id):
    if item_id is None:
        return None
    return conn.execute("SELECT key FROM items WHERE id=?", (item_id,)).fetchone()[0]


def _milestone_name(conn, milestone_id):
    if milestone_id is None:
        return None
    return conn.execute("SELECT name FROM milestones WHERE id=?", (milestone_id,)).fetchone()[0]


def _milestone_id(conn, name):
    row = conn.execute("SELECT id FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone()
    if row is None:
        raise BoardError(f"unknown milestone {name}")
    return row[0]


def add_item(conn, prefix: str, kind: str, title: str, *, body="", priority="p2", risk=None, repo=None,
             parent: str | None = None, actor="main") -> str:
    check_value("kind", kind, KINDS)
    check_value("priority", priority, PRIORITIES)
    check_value("risk", risk, RISKS)
    parent_id = get_item(conn, parent)["id"] if parent else None
    number = conn.execute("SELECT coalesce(max(number), 0) + 1 FROM items WHERE project_id=1").fetchone()[0]
    key = f"{prefix}-{number}"
    cur = conn.execute(
        "INSERT INTO items(project_id, number, key, kind, title, body, priority, risk, repo_path, parent_item_id)"
        " VALUES (1,?,?,?,?,?,?,?,?,?)", (number, key, kind, title, body, priority, risk, repo, parent_id))
    log_event(conn, cur.lastrowid, actor, "created", None, title)
    return key


def set_fields(conn, key: str, actor: str, **fields) -> list[str]:
    """Change fields by CLI name; log each real change; a stage change also sets the derived status."""
    item = get_item(conn, key)
    if fields.get("stage") is not None and "status" not in fields:
        check_value("stage", fields["stage"], STAGES)
        fields["status"] = STAGE_STATUS[fields["stage"]]
    changes, shown = {}, []
    for name, value in fields.items():
        if name not in _FIELDS:
            raise BoardError(f"unknown field {name}")
        column, allowed = _FIELDS[name]
        if value is None and name in _NOT_NULL:
            raise BoardError(f"{name} cannot be empty")
        check_value(name, value, allowed)
        old = item[column]
        if name == "parent":
            new_id = get_item(conn, value)["id"] if value else None
            if new_id == item["id"]:
                raise BoardError(f"{key} cannot be its own parent")
            old_shown, new_shown, value = _key_of(conn, old), value, new_id
        elif name == "milestone":
            new_id = _milestone_id(conn, value) if value else None
            old_shown, new_shown, value = _milestone_name(conn, old), value, new_id
        else:
            old_shown, new_shown = old, value
        if old == value:
            continue
        changes[column] = value
        shown.append(name)
        log_event(conn, item["id"], actor, name, old_shown, new_shown)
    if changes:
        update_row(conn, "items", item["id"], **changes)
    return shown


def item_dict(conn, row, full=False) -> dict:
    item_id = row["id"]
    data = {
        "key": row["key"], "kind": row["kind"], "title": row["title"], "status": row["status"],
        "stage": row["stage"], "priority": row["priority"], "assignee": row["assignee"], "risk": row["risk"],
        "estimate": row["estimate"], "repo": row["repo_path"], "parent": _key_of(conn, row["parent_item_id"]),
        "milestone": _milestone_name(conn, row["milestone_id"]),
        "labels": [r[0] for r in conn.execute("SELECT label FROM item_labels WHERE item_id=? ORDER BY label", (item_id,))],
        "files": [{"action": r[0], "path": r[1]} for r in
                  conn.execute("SELECT action, path FROM item_files WHERE item_id=? ORDER BY id", (item_id,))],
        "depends_on": [r[0] for r in conn.execute(
            "SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.depends_on_item_id"
            " WHERE d.item_id=? ORDER BY i.number", (item_id,))],
        "links": [{"kind": r[0], "target": r[1]} for r in
                  conn.execute("SELECT kind, target FROM item_links WHERE item_id=? ORDER BY id", (item_id,))],
    }
    if full:
        data["body"] = row["body"]
    return data


def list_items(conn, *, status=None, stage=None, kind=None, assignee=None, milestone=None, label=None, repo=None):
    where, params = ["i.project_id=1"], []
    for column, value in (("i.status", status), ("i.stage", stage), ("i.kind", kind),
                          ("i.assignee", assignee), ("i.repo_path", repo), ("m.name", milestone)):
        if value is not None:
            where.append(f"{column}=?"); params.append(value)
    if label is not None:
        where.append("EXISTS (SELECT 1 FROM item_labels l WHERE l.item_id=i.id AND l.label=?)"); params.append(label)
    sql = ("SELECT i.* FROM items i LEFT JOIN milestones m ON m.id=i.milestone_id WHERE "
           + " AND ".join(where) + " ORDER BY i.number")
    return conn.execute(sql, params).fetchall()


def history(conn, key: str) -> list[dict]:
    item = get_item(conn, key)
    return [{"at": r["created_at"], "actor": r["actor"], "field": r["field"], "old": r["old_value"], "new": r["new_value"]}
            for r in conn.execute("SELECT * FROM item_events WHERE item_id=? ORDER BY id", (item["id"],))]
