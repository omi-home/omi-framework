"""Read-only view of the board for the web page: one snapshot dict, one item detail."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import coordination, documents, store
from .agent_runs import list_runs, totals
from .findings import list_findings
from .items import get_item, history, item_dict, list_items
from .milestones import list_milestones
from .store import BoardError

EVENT_LIMIT = 30


def open_readonly(root: Path) -> sqlite3.Connection:
    """Open board.db read-only; never creates or migrates (unlike store.open_board)."""
    store.check_root(root)
    path = (store.board_dir(root) / "board.db").resolve()
    if not path.exists():
        raise BoardError(f"no board yet in {root}; import a plan first")
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _agent(runs, prefix):
    for r in reversed(runs):
        if (r["slot"] or "").startswith(prefix):
            return {k: r[k] for k in ("slot", "model", "effort", "profile", "harness", "account", "outcome", "at")}
    return None


def _item_extra(conn, row, stage_events) -> dict:
    key, item_id = row["key"], row["id"]
    data = item_dict(conn, row)
    events = stage_events.get(item_id, [])
    trail, reworks = {}, {}
    for e in events:
        trail[e["new_value"]] = e["created_at"]
        if e["new_value"] == "fixing":
            reworks[e["old_value"]] = reworks.get(e["old_value"], 0) + 1
    entry = len(events) - 1   # the event that first entered this wait: skip waiting -> gate -> waiting round trips
    if data.get("stage") == "waiting":
        while (entry >= 2 and events[entry - 1]["old_value"] == "waiting" and events[entry - 1]["new_value"] == "gate" and events[entry - 2]["new_value"] == "waiting"
               and events[entry]["old_value"] == events[entry - 1]["new_value"]):
            entry -= 2
    first = events[entry] if events else None
    runs = list_runs(conn, key)
    t = totals(conn, key)
    last = runs[-1] if runs else None
    data.update(
        stage_since=first["created_at"] if first else None,
        stage_before=first["old_value"] if first and data.get("stage") == "waiting" else None,
        cost_usd=t["cost_usd"], runs=t["runs"],
        last_run={"slot": last["slot"], "outcome": last["outcome"], "model": last["model"], "at": last["at"]}
        if last else None,
        open_findings=conn.execute("SELECT count(*) FROM findings WHERE found_in_item_id=? AND status='open'",
                                   (item_id,)).fetchone()[0],
        trail=trail, reworks=reworks,
        agents={"engineer": _agent(runs, "eng"), "review": _agent(runs, "rev")})
    return data


def _unhandled_findings(conn) -> list[dict]:
    created = {r["key"]: r["created_at"] for r in conn.execute("SELECT key, created_at FROM findings")}
    return [{k: f[k] for k in ("key", "status", "severity", "repo", "file", "line_start", "line_end", "text",
                               "found_in", "fixed_by")} | {"created_at": created[f["key"]]}
            for f in list_findings(conn) if f["status"] in ("open", "planned")]


def snapshot(conn) -> dict:
    stage_events = {}
    for e in conn.execute("SELECT * FROM item_events WHERE field='stage' ORDER BY id"):
        stage_events.setdefault(e["item_id"], []).append(e)
    now = datetime.now(timezone.utc)
    events = [{"key": r["key"], "at": r["created_at"], "actor": r["actor"], "field": r["field"],
               "old": r["old_value"], "new": r["new_value"]}
              for r in conn.execute("SELECT e.*, i.key FROM item_events e JOIN items i ON i.id=e.item_id"
                                    " ORDER BY e.id DESC LIMIT ?", (EVENT_LIMIT,))]
    today = conn.execute("SELECT coalesce(sum(cost_usd), 0) FROM agent_runs WHERE substr(CASE WHEN outcome='running' THEN created_at ELSE updated_at END, 1, 10)=?",
                         (now.strftime("%Y-%m-%d"),)).fetchone()[0]
    project = conn.execute("SELECT name FROM projects WHERE id=1").fetchone()
    return {
        "project": project["name"] if project else "",
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "milestones": list_milestones(conn),
        "items": [_item_extra(conn, r, stage_events) for r in list_items(conn)],
        "locks": coordination.locks(conn),
        "queue": coordination.queue_list(conn),
        "findings": _unhandled_findings(conn),
        "documents": documents.list_docs(conn),
        "events": events,
        "totals": {**totals(conn, None), "today_cost_usd": round(today, 6)},
    }


def _item_documents(conn, data) -> list[dict]:
    """The item's and its parent's spec/plan/design links, each with the document's status (None: not synced yet)."""
    links = list(data["links"])
    if data["parent"]:
        links += item_dict(conn, get_item(conn, data["parent"]))["links"]
    out, seen = [], set()
    for link in links:
        if link["kind"] not in ("spec", "plan", "design"):
            continue
        path = link["target"].rstrip("/")
        if link["kind"] == "design":   # a design document is its folder docs/design/<feature>, as plan_import links it
            path = "/".join(path.split("/")[:3])
        if path not in seen:
            seen.add(path)
            row = conn.execute("SELECT status FROM documents WHERE path=?", (path,)).fetchone()
            out.append({"kind": link["kind"], "path": path, "status": row["status"] if row else None})
    return out


def item_detail(conn, key: str) -> dict:
    data = item_dict(conn, get_item(conn, key), full=True)
    data["documents"] = _item_documents(conn, data)
    data.update(history=history(conn, key), runs=list_runs(conn, key), totals=totals(conn, key),
                findings=list_findings(conn, item=key))
    return data
