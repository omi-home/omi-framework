"""File locks (all of an item's files or none) and the serialized merge queue (one item `merging` at a time).

Run inside transaction(): BEGIN IMMEDIATE makes check-then-insert atomic across processes.
"""
from .items.adapters.sqlite_items import SqliteItems
from .shared.adapters.sqlite.connection import update_row
from .shared.domain.errors import BoardError

get_item = lambda conn, key: SqliteItems(conn).get_item(key)
log_event = lambda conn, item_id, actor, field, old, new: SqliteItems(conn).log_event(item_id, actor, field, old, new)


def _files(conn, item) -> list[str]:
    return [r[0] for r in conn.execute("SELECT path FROM item_files WHERE item_id=? ORDER BY id", (item["id"],))]


def lock(conn, key: str, actor: str) -> list[str]:
    item = SqliteItems(conn).get_item(key)
    repo, paths = item["repo_path"] or "", _files(conn, item)
    held = []
    for path in paths:
        row = conn.execute("SELECT i.key FROM file_locks l JOIN items i ON i.id=l.item_id"
                           " WHERE l.repo_path=? AND l.path=? AND l.item_id<>?", (repo, path, item["id"])).fetchone()
        if row:
            held.append(f"{path} ({row[0]})")
    if held:
        raise BoardError(f"locked: {', '.join(held)}")
    new = [p for p in paths if conn.execute("INSERT OR IGNORE INTO file_locks(item_id, repo_path, path) VALUES (?,?,?)",
                                            (item["id"], repo, p)).rowcount]
    if new:
        SqliteItems(conn).log_event(item["id"], actor, "lock", None, ", ".join(new))
    return paths


def unlock(conn, key: str, actor: str) -> list[str]:
    item = SqliteItems(conn).get_item(key)
    paths = [r[0] for r in conn.execute("SELECT path FROM file_locks WHERE item_id=? ORDER BY id", (item["id"],))]
    if paths:
        conn.execute("DELETE FROM file_locks WHERE item_id=?", (item["id"],))
        SqliteItems(conn).log_event(item["id"], actor, "lock", ", ".join(paths), None)
    return paths


def locks(conn) -> list[dict]:
    return [{"repo": r[0], "path": r[1], "key": r[2]} for r in conn.execute(
        "SELECT l.repo_path, l.path, i.key FROM file_locks l JOIN items i ON i.id=l.item_id ORDER BY l.repo_path, l.path")]


def _queued(conn, item):
    return conn.execute("SELECT * FROM merge_queue WHERE item_id=?", (item["id"],)).fetchone()


def queue_add(conn, key: str, actor: str) -> None:
    item = SqliteItems(conn).get_item(key)
    if _queued(conn, item):
        raise BoardError(f"{key} is already in the merge queue")
    conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (item["id"],))
    SqliteItems(conn).log_event(item["id"], actor, "queue", None, "queued")


def queue_next(conn, actor: str) -> str | None:
    """Oldest queued item -> merging; None while another item is merging or nothing is queued."""
    if conn.execute("SELECT 1 FROM merge_queue WHERE state='merging'").fetchone():
        return None
    row = conn.execute("SELECT q.id, q.item_id, i.key FROM merge_queue q JOIN items i ON i.id=q.item_id"
                       " WHERE q.state='queued' ORDER BY q.id LIMIT 1").fetchone()
    if row is None:
        return None
    update_row(conn, "merge_queue", row["id"], state="merging")
    SqliteItems(conn).log_event(row["item_id"], actor, "queue", "queued", "merging")
    return row["key"]


def queue_requeue(conn, key: str, actor: str) -> None:
    """Back to the end as `queued`: order is row id, so re-insert."""
    item = SqliteItems(conn).get_item(key)
    row = _queued(conn, item)
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    conn.execute("DELETE FROM merge_queue WHERE id=?", (row["id"],))
    conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (item["id"],))
    SqliteItems(conn).log_event(item["id"], actor, "queue", row["state"], "queued")


def queue_done(conn, key: str, actor: str) -> None:
    item = SqliteItems(conn).get_item(key)
    row = _queued(conn, item)
    if row is None:
        raise BoardError(f"{key} is not in the merge queue")
    conn.execute("DELETE FROM merge_queue WHERE id=?", (row["id"],))
    SqliteItems(conn).log_event(item["id"], actor, "queue", row["state"], None)


def queue_list(conn) -> list[dict]:
    rows = conn.execute("SELECT i.key, q.state FROM merge_queue q JOIN items i ON i.id=q.item_id ORDER BY q.id")
    return [{"position": n, "key": r[0], "state": r[1]} for n, r in enumerate(rows, start=1)]
