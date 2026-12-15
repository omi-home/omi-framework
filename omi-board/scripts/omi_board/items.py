"""Work items: create, read, change fields (one item_events row per change), list, history.

Callers run these inside transaction(): the next number is read under the write lock.
"""
import re
from pathlib import Path

from .shared.adapters.sqlite.connection import update_row
from .shared.domain.errors import BoardError

KINDS = ("epic", "feature", "nfr", "change", "task", "bug", "chore")
KIND_TAG = {"epic": "Epic", "feature": "FR", "nfr": "NFR", "change": "CR", "task": "Task", "bug": "Bug", "chore": "Chore"}
EPIC_CHILD_KINDS = ("feature", "nfr", "change")
STATUSES = ("todo", "in_progress", "in_review", "done", "blocked", "cancelled")
STAGES = ("ready", "running", "gate", "review", "merging", "done", "fixing", "waiting")
PRIORITIES = ("p0", "p1", "p2", "p3")
RISKS = ("low", "medium", "high")
LEVELS = ("low", "medium", "high")
FILE_ACTIONS = ("create", "modify", "test")
STAGE_STATUS = {"ready": "todo", "running": "in_progress", "fixing": "in_progress", "gate": "in_review",
                "review": "in_review", "merging": "in_review", "done": "done"}
# `waiting` is not in STAGE_STATUS: moving there keeps the item's status.

# CLI field name -> (column, allowed values or None for free text). parent/milestone hold keys/names, resolved below.
_FIELDS = {
    "title": ("title", None), "body": ("body", None), "priority": ("priority", PRIORITIES),
    "risk": ("risk", RISKS), "level": ("level", LEVELS), "estimate": ("estimate", None), "repo": ("repo_path", None),
    "assignee": ("assignee", None), "status": ("status", STATUSES), "stage": ("stage", STAGES),
    "parent": ("parent_item_id", None), "milestone": ("milestone_id", None),
}
_NOT_NULL = {"title", "body", "priority", "status"}


def check_value(field: str, value, allowed) -> None:
    if value is not None and allowed and value not in allowed:
        raise BoardError(f"{field} '{value}' must be one of {'|'.join(allowed)}")


_TEMPLATES = Path(__file__).resolve().parent / "templates"
_SECTION = re.compile(r"^##\s+(.+?)\s*$", re.M)
_OPTIONAL = re.compile(r"\s*\(optional\)$", re.I)
# shortcut: the epic template lives here, not in templates/epic.md, which the task's file list left out.
_EPIC_TEMPLATE = """## Goal

<The outcome the features under this epic add up to.>

## Features (optional)

- <A feature, NFR or CR this epic groups; link them with `--parent`.>

## Done when

- [ ] <A check that shows the whole epic is done.>
"""


def template(kind: str) -> str:
    check_value("kind", kind, KINDS)
    return _EPIC_TEMPLATE if kind == "epic" else (_TEMPLATES / f"{kind}.md").read_text(encoding="utf-8")


def missing_sections(kind: str, body: str) -> list[str]:
    """Required `## ` headings of the kind's template that the body lacks (a heading ending in `(optional)` may go)."""
    have = {_OPTIONAL.sub("", h).rstrip(":").strip().lower() for h in _SECTION.findall(body)}
    return [h for h in _SECTION.findall(template(kind)) if not _OPTIONAL.search(h) and h.lower() not in have]


def tagged(kind: str, title: str) -> str:
    """`[FR] Login`: the type tag the CLI prints before a title (titles are stored without it)."""
    return f"[{KIND_TAG.get(kind, kind)}] {title}"


def check_parent(conn, kind: str, parent_id) -> None:
    """An epic has no parent; an epic's direct children are features, NFRs and CRs."""
    if parent_id is None:
        return
    if kind == "epic":
        raise BoardError("an epic cannot have a parent")
    parent = conn.execute("SELECT key, kind FROM items WHERE id=?", (parent_id,)).fetchone()
    if parent["kind"] == "epic" and kind not in EPIC_CHILD_KINDS:
        raise BoardError(f"a {kind} cannot be in epic {parent['key']}: an epic holds only "
                         f"{', '.join(EPIC_CHILD_KINDS)}; put it under one of those")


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


def add_item(conn, prefix: str, kind: str, title: str, *, body="", priority="p2", risk=None, level=None, repo=None,
             parent: str | None = None, actor="main") -> str:
    check_value("kind", kind, KINDS)
    check_value("priority", priority, PRIORITIES)
    check_value("risk", risk, RISKS)
    check_value("level", level, LEVELS)
    parent_id = get_item(conn, parent)["id"] if parent else None
    check_parent(conn, kind, parent_id)
    number = conn.execute("SELECT coalesce(max(number), 0) + 1 FROM items WHERE project_id=1").fetchone()[0]
    key = f"{prefix}-{number}"
    columns = {"project_id": 1, "number": number, "key": key, "kind": kind, "title": title, "body": body,
               "priority": priority, "risk": risk, "repo_path": repo, "parent_item_id": parent_id}
    if level is not None:   # only when given, so boards on older migrations (upgrade tests) still take an add
        columns["level"] = level
    cur = conn.execute(f"INSERT INTO items({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                       tuple(columns.values()))
    log_event(conn, cur.lastrowid, actor, "created", None, title)
    return key


def set_fields(conn, key: str, actor: str, reason: str | None = None, **fields) -> list[str]:
    """Change fields by CLI name; log each real change; a stage change also sets the derived status.

    `reason` is required with status `cancelled` (and refused with any other change): it goes into the
    item's history as a `cancelled` event. Cancelling clears the stage and is refused while an item in
    an open status depends on this one, while the squad works on it (a blocked item has stopped), or
    while it is merging; a `queued` merge-queue row is removed in the same transaction so no drainer
    can later merge a cancelled task. A `done` set by hand (without a `stage`) is refused the same way
    while the squad works on it or it is merging, and a `queued` row is removed the same way; the
    squad's own stage path to `done` after a merge is not guarded."""
    item = get_item(conn, key)
    # A stage change (the squad's merge path) derives status `done`; a hand-set `done` is a status-only
    # change. Capture it before the derivation below adds `status` to a stage-only change.
    hand_done = fields.get("status") == "done" and fields.get("stage") is None
    if fields.get("stage") is not None and "status" not in fields:
        check_value("stage", fields["stage"], STAGES)
        if fields["stage"] in STAGE_STATUS:
            fields["status"] = STAGE_STATUS[fields["stage"]]
    if fields.get("status") == "done" and "stage" not in fields and item["stage"] is not None:
        fields["stage"] = "done"
    if hand_done and item["status"] != "done":
        # Hand-closing while the squad works would free its locks and queue row under a live pipeline.
        # A blocked item has stopped (as with `cancelled`), so the guard skips it.
        if item["stage"] in ("running", "fixing", "gate", "review", "merging") and item["status"] != "blocked":
            raise BoardError(f"{key}: cannot set done while the squad works on it (stage {item['stage']}); "
                             "wait for it to stop")
        queued = conn.execute("SELECT state FROM merge_queue WHERE item_id=?", (item["id"],)).fetchone()
        if queued is not None and queued[0] == "merging":
            raise BoardError(f"{key}: cannot set done while it is merging")
    cancelling = fields.get("status") == "cancelled"
    if reason is not None and not cancelling:
        raise BoardError("a cancel reason needs --status cancelled")
    if cancelling:
        if not reason or not str(reason).strip():
            raise BoardError(f"{key}: cancelled needs a reason (--reason <text>)")
        # A blocked item has stopped (max_attempts/no report keep its stage), though its stage is active:
        # it is the main reason to cancel, so the squad-at-work guard skips it.
        if item["stage"] in ("running", "fixing", "gate", "review", "merging") and item["status"] != "blocked":
            raise BoardError(f"{key}: cannot cancel while the squad works on it (stage {item['stage']}); "
                             "wait for it to stop")
        queued = conn.execute("SELECT state FROM merge_queue WHERE item_id=?", (item["id"],)).fetchone()
        if queued is not None and queued[0] == "merging":
            raise BoardError(f"{key}: cannot cancel while it is merging")
        dependents = [r[0] for r in conn.execute(
            "SELECT i.key FROM item_dependencies d JOIN items i ON i.id=d.item_id"
            " WHERE d.depends_on_item_id=? AND i.status NOT IN ('done','cancelled') ORDER BY i.number",
            (item["id"],))]
        if dependents:
            raise BoardError(f"{key}: cannot cancel, {', '.join(dependents)} depend on it; "
                             "remove the dependency in the plan first")
        if "stage" not in fields:
            fields["stage"] = None
    cancelled_reason = str(reason).strip() if cancelling else None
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
            check_parent(conn, item["kind"], new_id)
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
    if changes.get("status") == "cancelled":
        log_event(conn, item["id"], actor, "cancelled", None, cancelled_reason)
        shown.append("cancelled")
        # A queued row left behind would let a later drain_queue merge a cancelled task into develop;
        # a merging row was refused above, so only `queued` can remain here. Removed in this transaction.
        if conn.execute("DELETE FROM merge_queue WHERE item_id=? AND state='queued'", (item["id"],)).rowcount:
            log_event(conn, item["id"], actor, "queue", "queued", None)
            shown.append("queue")
    if hand_done and changes.get("status") == "done":
        # Same as a cancel above: only `queued` can remain (a merging row was refused), and a later
        # drain must never merge a task already closed by hand.
        if conn.execute("DELETE FROM merge_queue WHERE item_id=? AND state='queued'", (item["id"],)).rowcount:
            log_event(conn, item["id"], actor, "queue", "queued", None)
            shown.append("queue")
    if changes.get("stage") == "done" or changes.get("status") in ("done", "cancelled"):
        from .coordination import unlock

        unlock(conn, key, actor)
    return shown


def set_files(conn, key: str, files: list[tuple[str, str]], actor: str) -> bool:
    """Replace the item's Files with `files` (action, path), dropping repeated paths (first kept);
    True when they changed, logging one `files` event. Body of plan_import._sync_files."""
    wanted, seen = [], set()
    for action, path in files:
        check_value("file action", action, FILE_ACTIONS)
        if path not in seen:
            seen.add(path)
            wanted.append((action, path))
    item_id = get_item(conn, key)["id"]
    current = [(r["action"], r["path"]) for r in
               conn.execute("SELECT action, path FROM item_files WHERE item_id=? ORDER BY id", (item_id,))]
    if current == wanted:
        return False
    conn.execute("DELETE FROM item_files WHERE item_id=?", (item_id,))
    conn.executemany("INSERT INTO item_files(item_id, path, action) VALUES (?,?,?)",
                     [(item_id, path, action) for action, path in wanted])
    log_event(conn, item_id, actor, "files", ", ".join(p for _, p in current) or None,
              ", ".join(p for _, p in wanted) or None)
    return True


def effective_level(level, risk) -> str:
    """The level a task runs at: its own, else its risk's (low, medium, high), else low."""
    return level or risk or "low"


def item_dict(conn, row, full=False) -> dict:
    item_id = row["id"]
    data = {
        "key": row["key"], "kind": row["kind"], "title": row["title"], "status": row["status"],
        "stage": row["stage"], "priority": row["priority"], "assignee": row["assignee"], "risk": row["risk"],
        "level": row["level"], "effective_level": effective_level(row["level"], row["risk"]),
        "estimate": row["estimate"], "repo": row["repo_path"], "plan_task_number": row["plan_task_number"],
        "parent": _key_of(conn, row["parent_item_id"]),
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


# ---- labels, links, dependencies (each change writes an event: new = added value, old = removed value) ----

LINK_KINDS = ("spec", "plan", "design", "branch", "pr")


def add_label(conn, key: str, label: str, actor: str) -> bool:
    item = get_item(conn, key)
    if conn.execute("INSERT OR IGNORE INTO item_labels(item_id, label) VALUES (?,?)", (item["id"], label)).rowcount:
        log_event(conn, item["id"], actor, "label", None, label)
        return True
    return False


def remove_label(conn, key: str, label: str, actor: str) -> bool:
    item = get_item(conn, key)
    if conn.execute("DELETE FROM item_labels WHERE item_id=? AND label=?", (item["id"], label)).rowcount:
        log_event(conn, item["id"], actor, "label", label, None)
        return True
    return False


def add_link(conn, key: str, kind: str, target: str, actor: str) -> bool:
    check_value("link kind", kind, LINK_KINDS)
    item = get_item(conn, key)
    if conn.execute("INSERT OR IGNORE INTO item_links(item_id, kind, target) VALUES (?,?,?)",
                    (item["id"], kind, target)).rowcount:
        log_event(conn, item["id"], actor, "link", None, f"{kind}:{target}")
        return True
    return False


def remove_link(conn, key: str, kind: str, target: str, actor: str) -> bool:
    item = get_item(conn, key)
    if conn.execute("DELETE FROM item_links WHERE item_id=? AND kind=? AND target=?",
                    (item["id"], kind, target)).rowcount:
        log_event(conn, item["id"], actor, "link", f"{kind}:{target}", None)
        return True
    return False


def _cycle_path(conn, item_id: int, depends_on_id: int) -> list[int] | None:
    """BFS from depends_on along existing dependencies; the path back to item_id if adding the edge closes a cycle."""
    previous, queue = {depends_on_id: None}, [depends_on_id]
    while queue:
        current = queue.pop(0)
        if current == item_id:
            path = []
            while current is not None:
                path.append(current)
                current = previous[current]
            return [item_id] + path[::-1]
        for (nxt,) in conn.execute("SELECT depends_on_item_id FROM item_dependencies WHERE item_id=?", (current,)):
            if nxt not in previous:
                previous[nxt] = current
                queue.append(nxt)
    return None


def add_dependency(conn, key: str, depends_on_key: str, actor: str) -> bool:
    item, other = get_item(conn, key), get_item(conn, depends_on_key)
    if item["id"] == other["id"]:
        raise BoardError(f"{key} cannot depend on itself")
    cycle = _cycle_path(conn, item["id"], other["id"])
    if cycle:
        raise BoardError("dependency cycle: " + " -> ".join(_key_of(conn, i) for i in cycle))
    if conn.execute("INSERT OR IGNORE INTO item_dependencies(item_id, depends_on_item_id) VALUES (?,?)",
                    (item["id"], other["id"])).rowcount:
        log_event(conn, item["id"], actor, "depends_on", None, depends_on_key)
        return True
    return False


def remove_dependency(conn, key: str, depends_on_key: str, actor: str) -> bool:
    item, other = get_item(conn, key), get_item(conn, depends_on_key)
    if conn.execute("DELETE FROM item_dependencies WHERE item_id=? AND depends_on_item_id=?",
                    (item["id"], other["id"])).rowcount:
        log_event(conn, item["id"], actor, "depends_on", depends_on_key, None)
        return True
    return False
