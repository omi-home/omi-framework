"""Findings that do not block a merge (spec 6.16): recorded from review `quick` lines, matched to a new task by
its own files only (at most 3, only nits, oldest first), then planned -> fixed, released or dismissed.
"""
import re

from .entry import wiring
from .items.use_cases.show_item import get_item
from .shared.adapters.sqlite.connection import update_row
from .shared.domain.errors import BoardError


def _ports(conn):
    return wiring.items_ports(conn)


def _item(conn, key):
    return get_item(_ports(conn), key)


def _event(conn, item_id, actor, field, old, new):
    _ports(conn).items.log_event(item_id, actor, field, old, new)

SEVERITIES = ("bug", "risk", "nit", "q")
_QUICK = re.compile(r"^[-*]?\s*`?(?:(?P<file>[^\s:`]+):)?L(?P<a>\d+)(?:-L?(?P<b>\d+))?: "
                    r"(?:🔴 |🟡 |🔵 |❓ )?(?P<sev>bug|risk|nit|q): (?P<text>.+?)`?$")


def parse_quick(text: str, default_file: str | None) -> list[dict]:
    found = []
    for line in text.splitlines():
        m = _QUICK.match(line.strip())
        if not m:
            continue
        file = m.group("file") or default_file
        if not file:
            raise BoardError(f"no file in '{line.strip()}': pass --file")
        found.append({"file": file, "line_start": int(m.group("a")), "line_end": int(m.group("b")) if m.group("b") else None,
                      "severity": m.group("sev"), "text": m.group("text").strip()})
    return found


def _row(conn, key: str):
    row = conn.execute("SELECT * FROM findings WHERE key=?", (key,)).fetchone()
    if row is None:
        raise BoardError(f"unknown finding {key}")
    return row


def _item_key(conn, item_id):
    return conn.execute("SELECT key FROM items WHERE id=?", (item_id,)).fetchone()[0] if item_id else None


def _dict(conn, r) -> dict:
    return {"key": r["key"], "status": r["status"], "severity": r["severity"], "repo": r["repo_path"],
            "file": r["file_path"], "line_start": r["line_start"], "line_end": r["line_end"], "text": r["text"],
            "found_in": _item_key(conn, r["found_in_item_id"]), "fixed_by": _item_key(conn, r["fixed_by_item_id"]),
            "reason": r["reason"]}


def show(conn, key: str) -> dict:
    return _dict(conn, _row(conn, key))


def _set_status(conn, row, status: str, actor: str, **fields) -> None:
    update_row(conn, "findings", row["id"], status=status, **fields)
    item_id = fields.get("fixed_by_item_id") or row["fixed_by_item_id"]
    if item_id:
        _event(conn, item_id, actor, "finding", f"{row['key']} {row['status']}", f"{row['key']} {status}")


def add_finding(conn, *, item: str | None, repo: str | None, file: str, line_start: int, line_end: int | None,
                severity: str, text: str, actor) -> str:
    if severity not in SEVERITIES:
        raise BoardError(f"severity '{severity}' must be one of {'|'.join(SEVERITIES)}")
    found_in = _item(conn, item) if item else None
    if repo is None and found_in is not None:
        repo = found_in["repo_path"]
    number = conn.execute("SELECT coalesce(max(number), 0) + 1 FROM findings").fetchone()[0]
    key = f"F-{number}"
    conn.execute("INSERT INTO findings(number, key, found_in_item_id, repo_path, file_path, line_start, line_end,"
                 " severity, text) VALUES (?,?,?,?,?,?,?,?,?)",
                 (number, key, found_in["id"] if found_in else None, repo, file, line_start, line_end, severity, text))
    if found_in is not None:
        _event(conn, found_in["id"], actor, "finding", None, f"{key} open")
    return key


def list_findings(conn, *, status=None, repo=None, file=None, item=None) -> list[dict]:
    where, params = [], []
    for column, value in (("status", status), ("repo_path", repo), ("file_path", file)):
        if value is not None:
            where.append(f"{column}=?"); params.append(value)
    if item is not None:
        item_id = _item(conn, item)["id"]
        where.append("(found_in_item_id=? OR fixed_by_item_id=?)"); params += [item_id, item_id]
    sql = "SELECT * FROM findings" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY number"
    return [_dict(conn, r) for r in conn.execute(sql, params)]


def match(conn, key: str, limit: int = 3) -> list[dict]:
    """Open nit findings on the item's own files (same repo), oldest first; never risk or q, and never a finding
    whose text has an `outside Files:` marker (its fix needs a file outside the task's Files)."""
    item = _item(conn, key)
    rows = conn.execute(
        "SELECT f.* FROM findings f JOIN item_files x ON x.item_id=? AND x.path=f.file_path"
        " WHERE f.status='open' AND f.severity='nit' AND coalesce(f.repo_path,'')=?"
        " AND f.text NOT LIKE '%outside Files:%'"
        " ORDER BY f.number LIMIT ?", (item["id"], item["repo_path"] or "", limit))
    return [_dict(conn, r) for r in rows]


def plan(conn, finding_keys: list[str], item_key: str, actor) -> list[str]:
    item = _item(conn, item_key)
    rows = [_row(conn, k) for k in finding_keys]
    not_open = [f"{r['key']} ({r['status']})" for r in rows if r["status"] != "open"]
    if not_open:
        raise BoardError(f"not open: {', '.join(not_open)}")
    for r in rows:
        _set_status(conn, r, "planned", actor, fixed_by_item_id=item["id"])
    return [r["key"] for r in rows]


def release(conn, *, findings: list[str] = (), item: str | None = None, actor) -> list[str]:
    if item is not None:
        rows = conn.execute("SELECT * FROM findings WHERE status='planned' AND fixed_by_item_id=? ORDER BY number",
                            (_item(conn, item)["id"],)).fetchall()
    else:
        rows = [_row(conn, k) for k in findings]
        not_planned = [f"{r['key']} ({r['status']})" for r in rows if r["status"] != "planned"]
        if not_planned:
            raise BoardError(f"not planned: {', '.join(not_planned)}")
    for r in rows:
        _set_status(conn, r, "open", actor)
        update_row(conn, "findings", r["id"], fixed_by_item_id=None)
    return [r["key"] for r in rows]


def resolve(conn, item_key: str, actor) -> list[str]:
    rows = conn.execute("SELECT * FROM findings WHERE status='planned' AND fixed_by_item_id=? ORDER BY number",
                        (_item(conn, item_key)["id"],)).fetchall()
    for r in rows:
        _set_status(conn, r, "fixed", actor)
    return [r["key"] for r in rows]


def dismiss(conn, key: str, reason: str, actor) -> None:
    row = _row(conn, key)
    if row["status"] in ("fixed", "dismissed"):
        raise BoardError(f"{key} is already {row['status']}")
    _set_status(conn, row, "dismissed", actor, reason=reason)
    if row["fixed_by_item_id"]:
        update_row(conn, "findings", row["id"], fixed_by_item_id=None)
