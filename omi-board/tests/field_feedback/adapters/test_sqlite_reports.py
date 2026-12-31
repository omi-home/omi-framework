import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

DICT_KEYS = {"key", "kind", "status", "plugin", "title", "body", "blocked", "reason", "same_as",
             "former_item", "fixes", "created_at"}


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn
    conn.close()


def _add(reports, *, kind="bug", plugin="omi-squad", title="gate ignores verify paths", body="text",
         blocked=False):
    with transaction(reports.conn):
        return reports.add(kind, plugin, title, body, blocked)


def _fix_item(conn, title, status=None):
    ip = items_ports(conn)
    with transaction(conn):
        key = add_item(ip, "OMI", "task", title, body="", risk=None, level=None, repo=None, parent=None,
                       actor="main")
        if status:
            set_fields(ip, key, "main", status=status, reason="closed" if status == "cancelled" else None)
        return ip.items.get_item(key)["id"]


def _link(conn, report_key, item_id):
    report_id = conn.execute("SELECT id FROM feedback_reports WHERE key=?", (report_key,)).fetchone()[0]
    conn.execute("INSERT INTO feedback_fixes(report_id, item_id, origin) VALUES (?,?, 'plan')", (report_id, item_id))


def test_add_number_is_highest_plus_one_and_get_returns_the_report(board):
    reports = SqliteReports(board)
    conn = board
    conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body)"
                 " VALUES (1, 7, 'FB-7', 'bug', '', 'old', 'body')")
    assert _add(reports) == "FB-8"
    assert _add(reports, kind="idea", plugin="omi-board", title="more room", body="An idea.", blocked=True) == "FB-9"
    d = reports.get("FB-9")
    assert set(d) == DICT_KEYS
    assert (d["key"], d["kind"], d["status"], d["plugin"], d["title"], d["body"],
            d["blocked"], d["reason"], d["same_as"], d["former_item"], d["fixes"]) == (
        "FB-9", "idea", "new", "omi-board", "more room", "An idea.", True, None, None, None, [])
    assert d["created_at"]


def test_get_of_an_unknown_key_is_refused(board):
    with pytest.raises(BoardError, match="unknown feedback FB-9"):
        SqliteReports(board).get("FB-9")


def test_same_as_of_gives_the_key_a_merged_report_was_merged_into(board):
    reports = SqliteReports(board)
    target = _add(reports, title="target")
    merged = _add(reports, title="merged")
    dismissed = _add(reports, title="dismissed")
    with transaction(board):
        reports.update(merged, status="dismissed", reason=f"same as {target}", same_as=target)
        reports.update(dismissed, status="dismissed", reason="not ours")
    assert reports.same_as_of(merged) == target
    assert reports.same_as_of(dismissed) is None
    assert reports.same_as_of(target) is None
    assert reports.same_as_of("FB-99") is None


def test_update_changes_fields(board):
    reports = SqliteReports(board)
    key = _add(reports)
    with transaction(board):
        reports.update(key, status="dismissed", reason="same problem", blocked=True)
    d = reports.get(key)
    assert (d["status"], d["reason"], d["blocked"]) == ("dismissed", "same problem", True)
    with pytest.raises(BoardError, match="unknown feedback FB-9"):
        reports.update("FB-9", status="done")


def test_list_is_by_number_with_worked_out_status_and_fixes_by_number(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first")
    second = _add(reports, title="second")
    third = _add(reports, title="third")
    done_item = _fix_item(board, "Fix A", "done")
    todo_item = _fix_item(board, "Fix B", "todo")
    cancelled_item = _fix_item(board, "Fix C", "cancelled")
    with transaction(board):
        _link(board, second, done_item)
        _link(board, second, todo_item)
        _link(board, third, cancelled_item)
        second_id = board.execute("SELECT id FROM feedback_reports WHERE key=?", (second,)).fetchone()[0]
        first_id = board.execute("SELECT id FROM feedback_reports WHERE key=?", (first,)).fetchone()[0]
        board.execute("UPDATE feedback_reports SET same_as_id=? WHERE id=?", (first_id, second_id))
    rows = reports.list()
    assert [r["key"] for r in rows] == [first, second, third]
    assert [r["status"] for r in rows] == ["new", "planned", "new"]
    assert rows[1]["fixes"] == ["OMI-1", "OMI-2"]
    assert rows[1]["same_as"] == first and rows[0]["same_as"] is None
    with transaction(board):
        set_fields(items_ports(board), "OMI-2", "main", status="done")
    assert [r["status"] for r in reports.list()] == ["new", "done", "new"]


def test_list_reads_all_fixes_in_one_query(board):
    reports = SqliteReports(board)
    keys = []
    for n in range(3):
        key = _add(reports, title=f"problem {n}")
        _link(board, key, _fix_item(board, f"Fix {n}", "todo"))
        keys.append(key)
    former_item_id = _fix_item(board, "Former report", "done")
    with transaction(board):
        board.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                      " former_item_id) VALUES (1, 4, 'FB-4', 'bug', '', 'former', 'body', ?)", (former_item_id,))
        first_id = board.execute("SELECT id FROM feedback_reports WHERE key=?", (keys[0],)).fetchone()[0]
        former_id = board.execute("SELECT id FROM feedback_reports WHERE key='FB-4'").fetchone()[0]
        board.execute("UPDATE feedback_reports SET same_as_id=? WHERE id=?", (former_id, first_id))
    selects = []

    def trace(sql):
        if sql.lstrip().upper().startswith("SELECT"):
            selects.append(sql)
    board.set_trace_callback(trace)
    try:
        rows = reports.list()
    finally:
        board.set_trace_callback(None)
    assert len(rows) == 4
    assert sum("feedback_fixes" in s for s in selects) == 1
    assert len(selects) == 2
    by_key = {r["key"]: r for r in rows}
    assert by_key["FB-4"]["former_item"] == "OMI-4"
    assert by_key[keys[0]]["same_as"] == "FB-4"
    selects.clear()
    board.set_trace_callback(trace)
    try:
        d = reports.get(keys[0])
    finally:
        board.set_trace_callback(None)
    assert len(selects) == 2
    assert d["same_as"] == "FB-4"


def test_set_plan_fixes_replaces_only_plan_origin_and_status_of_reads_worked_out_status(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first")
    second = _add(reports, title="second")
    item = _fix_item(board, "Fix A", "todo")
    other = _fix_item(board, "Fix B", "todo")
    key = board.execute("SELECT key FROM items WHERE id=?", (item,)).fetchone()[0]
    other_key = board.execute("SELECT key FROM items WHERE id=?", (other,)).fetchone()[0]
    assert reports.status_of(first) == "new"
    assert reports.status_of("FB-99") is None
    with transaction(board):
        reports.add_fix(second, key, "hand")
        assert reports.set_plan_fixes(key, [first, second]) is True
        assert reports.set_plan_fixes(key, [first, second]) is False
        assert reports.set_plan_fixes(key, [first]) is False
        assert reports.set_plan_fixes(key, [second]) is True
        assert reports.set_plan_fixes(key, [second]) is False
        assert reports.set_plan_fixes(other_key, [first]) is True
    origins = dict(board.execute("SELECT f.report_id, f.origin FROM feedback_fixes f JOIN feedback_reports r"
                                 " ON r.id=f.report_id JOIN items i ON i.id=f.item_id WHERE i.key=?", (key,))
                   .fetchall())
    first_id = board.execute("SELECT id FROM feedback_reports WHERE key=?", (first,)).fetchone()[0]
    second_id = board.execute("SELECT id FROM feedback_reports WHERE key=?", (second,)).fetchone()[0]
    assert origins == {second_id: "hand"}
    assert reports.status_of(first) == "planned"
    assert reports.status_of(second) == "planned"
    with pytest.raises(BoardError, match="unknown item OMI-9"):
        reports.set_plan_fixes("OMI-9", [first])
    with pytest.raises(BoardError, match="unknown feedback FB-99"):
        reports.set_plan_fixes(key, ["FB-99"])
