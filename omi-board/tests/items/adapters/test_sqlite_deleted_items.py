"""SqliteDeletedItems adapter: the record of a delete, and the erase that takes every row of the item."""
import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.adapters.sqlite_deleted_items import SqliteDeletedItems
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, SqliteDeletedItems(conn), items_ports(conn)
    conn.close()


def _record(key, number, deleted_at, **extra):
    row = {"project_id": 1, "number": number, "key": key, "kind": "task", "title": f"T{number}",
           "parent_key": None, "reason": "dropped", "actor": "main", "deleted_at": deleted_at,
           "runs": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
           "cache_creation_tokens": 0, "cost_usd": 0.0}
    row.update(extra)
    return row


def test_add_get_and_list_newest_first(board):
    conn, deleted, p = board
    with transaction(conn):
        deleted.add(_record("OMI-1", 1, "2026-12-30T10:00:00.000Z"))
        deleted.add(_record("OMI-2", 2, "2026-12-31T09:00:00.000Z", parent_key="OMI-9"))
        deleted.add(_record("OMI-3", 3, "2026-12-31T09:00:00.000Z"))
    assert deleted.get("OMI-2")["parent_key"] == "OMI-9"
    assert (deleted.get("OMI-1")["kind"], deleted.get("OMI-1")["reason"], deleted.get("OMI-1")["actor"]) == \
           ("task", "dropped", "main")
    assert deleted.get("OMI-9") is None
    assert [r["key"] for r in deleted.list()] == ["OMI-3", "OMI-2", "OMI-1"]


def test_erase_takes_every_row_of_the_item_and_the_item(board):
    conn, deleted, p = board
    with transaction(conn):
        parent = add_item(p, "OMI", "task", "Parent")
        child = add_item(p, "OMI", "task", "Child", parent=parent)
        other = add_item(p, "OMI", "task", "Other")
        pid, cid, oid = (p.items.get_item(k)["id"] for k in (parent, child, other))
        p.items.add_label(pid, "ui", False)
        p.items.add_files(pid, ["a.py"], "scope")
        p.items.add_link(pid, "spec", "docs/x.md", False)
        p.items.add_dependency(pid, oid, False)
        p.items.add_dependency(oid, pid, False)
        conn.execute("INSERT INTO agent_runs(item_id, slot) VALUES (?, 'eng-1')", (pid,))
        conn.execute("INSERT INTO file_locks(item_id, repo_path, path) VALUES (?, '', 'a.py')", (pid,))
        conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (pid,))
        conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'working',"
                     " '2026-12-31T00:00:00.000Z')", (pid,))
        conn.execute("INSERT INTO findings(number, key, found_in_item_id, repo_path, file_path, line_start,"
                     " severity, text) VALUES (1, 'F-1', ?, 'r', 'a.py', 1, 'nit', 'one')", (pid,))
        conn.execute("INSERT INTO findings(number, key, repo_path, file_path, line_start, severity, text,"
                     " status, fixed_by_item_id) VALUES (2, 'F-2', 'r', 'a.py', 1, 'bug', 'two', 'planned', ?)",
                     (pid,))
        report = conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body)"
                              " VALUES (1, 1, 'FB-1', 'bug', 'p', 't', 'b')").lastrowid
        conn.execute("INSERT INTO feedback_fixes(report_id, item_id, origin) VALUES (?, ?, 'plan')", (report, pid))
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                    " former_item_id) VALUES (1, 2, 'FB-2', 'bug', '', 'Child', 'b', ?)", (cid,))
        deleted.add(_record(parent, 1, "2026-12-31T00:00:00.000Z"))
        deleted.erase(pid)
    for table in ("item_labels", "item_files", "item_links", "file_locks", "merge_queue", "agent_runs",
                  "item_events", "live_signs", "feedback_fixes"):
        assert conn.execute(f"SELECT count(*) FROM {table} WHERE item_id=?", (pid,)).fetchone()[0] == 0, table
    assert conn.execute("SELECT count(*) FROM item_dependencies WHERE item_id=? OR depends_on_item_id=?",
                        (pid, pid)).fetchone()[0] == 0
    found = conn.execute("SELECT found_in_item_id FROM findings WHERE key='F-1'").fetchone()
    planned = conn.execute("SELECT status, fixed_by_item_id FROM findings WHERE key='F-2'").fetchone()
    assert found["found_in_item_id"] is None
    assert (planned["status"], planned["fixed_by_item_id"]) == ("open", None)
    assert conn.execute("SELECT count(*) FROM feedback_reports WHERE key='FB-1'").fetchone()[0] == 1
    assert p.items.get_item(child)["parent_item_id"] is None   # the moved child stays, out of the parent
    assert p.items.get_item(other)["id"] == oid
    with pytest.raises(BoardError):
        p.items.get_item(parent)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
