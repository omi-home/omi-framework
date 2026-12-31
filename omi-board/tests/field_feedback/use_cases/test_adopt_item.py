import pytest
from helpers import make_root, run_cli

from omi_board.entry import wiring
from omi_board.field_feedback.use_cases.adopt_item import adopt_item
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.dependencies import add_dependency
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, wiring.field_feedback_ports(conn)
    conn.close()


def _add(conn, kind="task", title="omi-board: list fails badly", *, priority="p2", status="todo", parent=None,
         body="some body\n"):
    p = wiring.items_ports(conn)
    with transaction(conn):
        key = add_item(p, "OMI", kind, title, body=body, priority=priority, parent=parent, actor="main")
        if status != "todo":
            set_fields(p, key, "main", status=status, reason="dropped" if status == "cancelled" else None)
        return key


def test_adopt_moves_the_item_into_a_report_without_an_occurrence_line(board):
    conn, p = board
    key = _add(conn, "bug", "omi-board: list fails badly", priority="p1")
    item = p.items.get_item(key)
    assert adopt_item(p, key) == "FB-1"
    report = p.reports.get("FB-1")
    assert (report["kind"], report["plugin"], report["title"], report["body"], report["blocked"],
            report["status"], report["reason"], report["former_item"], report["fixes"]) == (
        "bug", "omi-board", "list fails badly", "some body\n", True, "new", None, key, [])
    assert report["created_at"] == item["created_at"]
    assert p.items.get_item(key)["title"] == "omi-board: list fails badly"
    assert [e["field"] for e in p.items.history(item["id"])] == ["created"]


def test_adopt_maps_kind_plugin_and_title_from_the_item(board):
    conn, p = board
    key = _add(conn, "chore", "No plugin here")
    assert adopt_item(p, key) == "FB-1"
    report = p.reports.get("FB-1")
    assert (report["kind"], report["plugin"], report["title"], report["blocked"]) == ("idea", "", "No plugin here", False)


def test_adopt_kind_and_plugin_override_the_item(board):
    conn, p = board
    key = _add(conn, "chore", "omi-board: list fails badly")
    assert adopt_item(p, key, kind="change", plugin="omi-squad") == "FB-1"
    report = p.reports.get("FB-1")
    assert (report["kind"], report["plugin"], report["title"]) == ("change", "omi-squad", "list fails badly")


def test_adopt_done_and_cancelled_items_keep_their_status(board):
    conn, p = board
    done = _add(conn, status="done")
    cancelled = _add(conn, status="cancelled")
    assert adopt_item(p, done) == "FB-1"
    assert adopt_item(p, cancelled) == "FB-2"
    assert (p.reports.get("FB-1")["status"], p.reports.get("FB-1")["reason"]) == ("done", None)
    assert (p.reports.get("FB-2")["status"], p.reports.get("FB-2")["reason"]) == (
        "dismissed", "closed before the Feedback section")


def test_adopt_refuses_an_item_moved_already(board):
    conn, p = board
    key = _add(conn)
    assert adopt_item(p, key) == "FB-1"
    with pytest.raises(BoardError, match=r"OMI-1 is already FB-1"):
        adopt_item(p, key)


def test_adopt_refuses_a_task_of_a_plan(board):
    conn, p = board
    key = _add(conn)
    with transaction(conn):
        conn.execute("UPDATE items SET plan_path='plan.md', plan_task_number=1 WHERE key=?", (key,))
    with pytest.raises(BoardError, match=r"OMI-1 belongs to a plan"):
        adopt_item(p, key)


def test_adopt_refuses_an_item_with_agent_runs(board):
    conn, p = board
    key = _add(conn)
    with transaction(conn):
        conn.execute("INSERT INTO agent_runs(item_id) VALUES (?)", (p.items.get_item(key)["id"],))
    with pytest.raises(BoardError, match=r"OMI-1 has agent runs: it stays an item"):
        adopt_item(p, key)


def test_adopt_refuses_an_item_with_children(board):
    conn, p = board
    key = _add(conn, kind="feature")
    _add(conn, parent=key)
    with pytest.raises(BoardError, match=r"OMI-1 has children: it stays an item"):
        adopt_item(p, key)


def test_adopt_refuses_an_item_another_open_item_depends_on(board):
    conn, p = board
    key = _add(conn)
    other = _add(conn)
    with transaction(conn):
        add_dependency(wiring.items_ports(conn), other, key, "main")
    with pytest.raises(BoardError, match=r"OMI-1: OMI-2 depends on it"):
        adopt_item(p, key)


def test_adopt_allows_an_item_a_moved_item_depended_on(board):
    conn, p = board
    first = _add(conn)
    second = _add(conn)
    with transaction(conn):
        add_dependency(wiring.items_ports(conn), second, first, "main")
    assert adopt_item(p, second) == "FB-1"
    assert adopt_item(p, first) == "FB-2"


def test_cancel_allows_an_item_a_moved_item_depended_on(board):
    conn, p = board
    first = _add(conn)
    second = _add(conn)
    with transaction(conn):
        add_dependency(wiring.items_ports(conn), second, first, "main")
    assert adopt_item(p, second) == "FB-1"
    with transaction(conn):
        set_fields(wiring.items_ports(conn), first, "main", status="cancelled", reason="no longer needed")
    assert p.items.get_item(first)["status"] == "cancelled"


def test_adopt_refuses_a_fix_of_an_open_report(board):
    conn, p = board
    key = _add(conn)
    report = p.reports.add("bug", "omi-squad", "a report", "text", False)
    with transaction(conn):
        p.reports.add_fix(report, key, "plan")
    with pytest.raises(BoardError, match=r"OMI-1 fixes FB-1: it stays an item"):
        adopt_item(p, key)


@pytest.mark.parametrize("status", ["done", "dismissed"])
def test_adopt_allows_a_fix_of_a_closed_report(board, status):
    conn, p = board
    key = _add(conn)
    report = p.reports.add("bug", "omi-squad", "a report", "text", False)
    with transaction(conn):
        p.reports.add_fix(report, key, "hand")
        p.reports.update(report, status=status, reason="reason" if status == "dismissed" else None)
    assert adopt_item(p, key) == "FB-2"


def test_adopt_syncs_the_parent_after_the_only_open_child_moves(board):
    conn, p = board
    parent = _add(conn, kind="feature")
    child = _add(conn, parent=parent)
    assert adopt_item(p, child) == "FB-1"
    assert p.items.get_item(parent)["status"] == "done"
    assert p.items.child_statuses(p.items.get_item(parent)["id"]) == []
    assert [e["field"] for e in p.items.history(p.items.get_item(parent)["id"])] == ["created", "status"]


def test_adopt_of_one_of_two_children_keeps_the_feature_and_epic_todo(board):
    conn, p = board
    epic = _add(conn, kind="epic")
    parent = _add(conn, kind="feature", parent=epic)
    first = _add(conn, parent=parent)
    _add(conn, parent=parent)
    assert adopt_item(p, first) == "FB-1"
    assert (p.items.get_item(parent)["status"], p.items.get_item(epic)["status"]) == ("todo", "todo")


def test_adopt_cli_prints_the_key_and_returns_one_on_refusal(tmp_path):
    root = make_root(tmp_path)
    assert run_cli(root, "add", "bug", "omi-board: list fails", "--priority", "p1")[0] == 0
    code, out, err = run_cli(root, "feedback", "adopt", "OMI-1")
    assert (code, out, err) == (0, "OMI-1 is now FB-1\n", "")
    assert run_cli(root, "feedback", "adopt", "OMI-1") == (
        1, "", "omi-board: OMI-1 is already FB-1\n")
