"""Milestones of project 1: add, list with item counts, close, and set an item's milestone."""
from datetime import date

from . import items
from .store import BoardError, update_row


def _row(conn, name: str):
    row = conn.execute("SELECT * FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone()
    if row is None:
        raise BoardError(f"unknown milestone {name}")
    return row


def _dict(conn, row) -> dict:
    done, total = conn.execute("SELECT coalesce(sum(status='done'), 0), count(*) FROM items WHERE milestone_id=?",
                               (row["id"],)).fetchone()
    return {"name": row["name"], "due_date": row["due_date"], "state": row["state"],
            "open_items": total - done, "done_items": done}


def add_milestone(conn, name: str, due_date: str | None) -> dict:
    if due_date is not None:
        try:
            date.fromisoformat(due_date)
        except ValueError:
            raise BoardError(f"due date '{due_date}' must be YYYY-MM-DD") from None
    if conn.execute("SELECT 1 FROM milestones WHERE project_id=1 AND name=?", (name,)).fetchone():
        raise BoardError(f"milestone {name} already exists")
    conn.execute("INSERT INTO milestones(project_id, name, due_date) VALUES (1,?,?)", (name, due_date))
    return _dict(conn, _row(conn, name))


def list_milestones(conn) -> list[dict]:
    return [_dict(conn, r) for r in conn.execute("SELECT * FROM milestones WHERE project_id=1 ORDER BY id")]


def close_milestone(conn, name: str) -> dict:
    row = _row(conn, name)
    update_row(conn, "milestones", row["id"], state="closed")
    return _dict(conn, _row(conn, name))


def set_milestone(conn, key: str, name: str | None, actor: str) -> list[str]:
    return items.set_fields(conn, key, actor, milestone=name)
