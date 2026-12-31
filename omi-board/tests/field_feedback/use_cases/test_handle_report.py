"""field_feedback/use_cases/handle_report.py: reading and acting on one report."""
import pytest
from helpers import make_root

from omi_board.entry.wiring import field_feedback_ports, items_ports
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.field_feedback.domain.occurrences import count_occurrences
from omi_board.field_feedback.use_cases.handle_report import dismiss, list_reports, plan, same, show
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

BODY = ("## What happened\n\nIt broke.\n\n## Expected\n\nIt works.\n\n## Framework\n\nomi-board 0.1\n\n"
        "## Reproduce\n\n1. Run.\n")
OCCURRENCES = "\n## Occurrences\n\n- 2026-12-09 minibox omi-board 0.1\n- 2026-12-11 other omi-board 0.1\n"


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn
    conn.close()


def _add(reports, *, plugin="omi-squad", title="gate ignores verify paths", body=BODY, blocked=False):
    with transaction(reports.conn):
        return reports.add("bug", plugin, title, body, blocked)


def _item(conn, title="Fix the gate", status="todo"):
    ip = items_ports(conn)
    with transaction(conn):
        key = add_item(ip, "OMI", "task", title, body="", risk=None, level=None, repo=None, parent=None,
                       actor="main")
        if status != "todo":
            set_fields(ip, key, "main", status=status, reason="closed" if status == "cancelled" else None)
        return key


def test_list_filters_by_status_and_plugin_and_counts_occurrences(board):
    reports = SqliteReports(board)
    p = field_feedback_ports(board)
    first = _add(reports, plugin="omi-squad", title="first", body=BODY + OCCURRENCES)
    second = _add(reports, plugin="omi-board", title="second")
    done = _add(reports, plugin="omi-squad", title="third")
    dismissed = _add(reports, plugin="omi-squad", title="fourth")
    fix_item = _item(board, "Fix second")
    with transaction(board):
        reports.add_fix(second, fix_item, "plan")
        reports.update(done, status="done")
        reports.update(dismissed, status="dismissed", reason="not ours")
    rows = list_reports(p)
    assert [r["key"] for r in rows] == [first, second, done, dismissed]
    assert [r["status"] for r in rows] == ["new", "planned", "done", "dismissed"]
    assert [r["seen"] for r in rows] == [2, 0, 0, 0]
    assert rows[0]["seen"] == count_occurrences(rows[0]["body"])
    assert [r["key"] for r in list_reports(p, status="open")] == [first, second]
    assert [r["key"] for r in list_reports(p, status="new")] == [first]
    assert [r["key"] for r in list_reports(p, status="planned")] == [second]
    assert [r["key"] for r in list_reports(p, status="done")] == [done]
    assert [r["key"] for r in list_reports(p, status="dismissed")] == [dismissed]
    assert [r["key"] for r in list_reports(p, plugin="omi-squad")] == [first, done, dismissed]
    assert [r["key"] for r in list_reports(p, status="open", plugin="omi-board")] == [second]
    assert list_reports(p, status="open", plugin="omi-skills") == []


def test_list_with_a_wrong_status_is_refused(board):
    with pytest.raises(BoardError, match="status 'closed' must be new\\|planned\\|done\\|dismissed\\|open"):
        list_reports(field_feedback_ports(board), status="closed")


def test_show_returns_the_fields_and_the_times_seen(board):
    reports = SqliteReports(board)
    key = _add(reports, body=BODY + OCCURRENCES, blocked=True)
    item = _item(board)
    with transaction(board):
        reports.add_fix(key, item, "hand")
    data = show(field_feedback_ports(board), key)
    assert data["seen"] == 2
    assert data["key"] == key and data["blocked"] is True
    assert data["fixes"] == ["OMI-1"] and data["body"] == BODY + OCCURRENCES
    with pytest.raises(BoardError, match="unknown feedback FB-9"):
        show(field_feedback_ports(board), "FB-9")


def test_plan_adds_a_hand_fix_and_a_repeat_changes_nothing(board):
    reports = SqliteReports(board)
    key = _add(reports)
    item = _item(board)
    p = field_feedback_ports(board)
    with transaction(board):
        plan(p, key, item)
    assert reports.get(key)["status"] == "planned"
    assert reports.get(key)["fixes"] == [item]
    with transaction(board):
        p.reports.add_fix(key, item, "hand")
    assert reports.get(key)["fixes"] == [item]
    with pytest.raises(BoardError, match="unknown item OMI-9"):
        with transaction(board):
            p.reports.add_fix(key, "OMI-9", "hand")


def test_plan_with_a_cancelled_item_is_refused_and_stores_no_fix(board):
    reports = SqliteReports(board)
    key = _add(reports)
    item = _item(board, status="cancelled")
    p = field_feedback_ports(board)
    with pytest.raises(BoardError, match=f"{item} is cancelled"):
        with transaction(board):
            plan(p, key, item)
    assert reports.get(key)["fixes"] == []
    assert reports.get(key)["status"] == "new"


def test_plan_with_a_moved_item_is_refused_and_stores_no_fix(board):
    reports = SqliteReports(board)
    p = field_feedback_ports(board)
    key = _add(reports)
    item = _item(board)
    with transaction(board):
        from omi_board.field_feedback.use_cases.adopt_item import adopt_item
        assert adopt_item(p, item) == "FB-2"
    with pytest.raises(BoardError, match=f"{item} is now FB-2"):
        with transaction(board):
            plan(p, key, item)
    assert reports.get(key)["fixes"] == []
    assert reports.get(key)["status"] == "new"


def test_plan_returns_the_status_worked_out_from_the_done_fix(board):
    reports = SqliteReports(board)
    p = field_feedback_ports(board)
    key = _add(reports)
    done_item = _item(board, "Done fix", "done")
    with transaction(board):
        assert plan(p, key, done_item) == "done"
    assert reports.get(key)["status"] == "done"

    second = _add(reports, title="second")
    todo_item = _item(board, "Todo fix")
    another_done = _item(board, "Another done fix", "done")
    with transaction(board):
        reports.add_fix(second, todo_item, "plan")
        assert plan(p, second, another_done) == "planned"
    assert reports.get(second)["status"] == "planned"

    third = _add(reports, title="third")
    cancelled_item = _item(board, "Cancelled fix", "cancelled")
    last_done = _item(board, "Last done fix", "done")
    with transaction(board):
        reports.add_fix(third, cancelled_item, "plan")
        assert plan(p, third, last_done) == "done"
    assert reports.get(third)["status"] == "done"


@pytest.mark.parametrize("action", ["plan", "dismiss", "same"])
@pytest.mark.parametrize("status", ["done", "dismissed"])
def test_actions_on_a_closed_report_are_refused(board, action, status):
    reports = SqliteReports(board)
    key = _add(reports)
    other = _add(reports, title="other")
    with transaction(board):
        reports.update(key, status=status, reason="reason" if status == "dismissed" else None)
    p = field_feedback_ports(board)
    item = _item(board)
    with pytest.raises(BoardError, match=f"{key} is already {status}"):
        with transaction(board):
            if action == "plan":
                plan(p, key, item)
            elif action == "dismiss":
                dismiss(p, key, "because")
            else:
                same(p, key, other)


def test_dismiss_stores_dismissed_and_the_reason(board):
    reports = SqliteReports(board)
    key = _add(reports)
    with transaction(board):
        dismiss(field_feedback_ports(board), key, "not ours")
    d = reports.get(key)
    assert (d["status"], d["reason"]) == ("dismissed", "not ours")


@pytest.mark.parametrize("reason", ["", "   "])
def test_dismiss_needs_a_reason(board, reason):
    key = _add(SqliteReports(board))
    with pytest.raises(BoardError, match="dismiss needs a reason"):
        dismiss(field_feedback_ports(board), key, reason)
    assert SqliteReports(board).get(key)["status"] == "new"


def test_same_dismisses_the_first_adds_its_dates_in_order_and_spreads_blocked(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first", body=BODY + OCCURRENCES, blocked=True)
    second = _add(reports, title="second", body=BODY + "\n## Occurrences\n\n- 2026-12-10 middle omi-board 0.1\n")
    with transaction(board):
        same(field_feedback_ports(board), first, second)
    a, b = reports.get(first), reports.get(second)
    assert (a["status"], a["reason"], a["same_as"]) == ("dismissed", f"same as {second}", second)
    assert [l for l in b["body"].splitlines() if l.startswith("- ")] == [
        "- 2026-12-10 middle omi-board 0.1",
        "- 2026-12-09 minibox omi-board 0.1",
        "- 2026-12-11 other omi-board 0.1",
    ]
    assert count_occurrences(b["body"]) == 3
    assert b["blocked"] is True


def test_same_keeps_blocked_false_when_neither_was_blocked(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first", body=BODY + OCCURRENCES)
    second = _add(reports, title="second")
    with transaction(board):
        same(field_feedback_ports(board), first, second)
    assert reports.get(second)["blocked"] is False


def test_same_with_itself_is_refused(board):
    key = _add(SqliteReports(board))
    with pytest.raises(BoardError, match=f"{key} cannot be the same as itself"):
        same(field_feedback_ports(board), key, key)


def _fixes_with_origin(conn, key):
    return conn.execute(
        "SELECT i.key, f.origin FROM feedback_fixes f JOIN feedback_reports r ON r.id=f.report_id"
        " JOIN items i ON i.id=f.item_id WHERE r.key=? ORDER BY i.number", (key,)).fetchall()


def test_same_transfers_the_fixes_with_their_origin(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first")
    second = _add(reports, title="second")
    item = _item(board, "Fix item")
    with transaction(board):
        reports.add_fix(first, item, "plan")
    with transaction(board):
        same(field_feedback_ports(board), first, second)
    assert reports.get(first)["status"] == "dismissed"
    assert reports.get(second)["status"] == "planned"
    assert reports.get(second)["fixes"] == [item]
    assert [(r["key"], r["origin"]) for r in _fixes_with_origin(board, second)] == [(item, "plan")]
    assert [(r["key"], r["origin"]) for r in _fixes_with_origin(board, first)] == [(item, "plan")]


def test_same_keeps_an_existing_fix_once_with_its_origin(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first")
    second = _add(reports, title="second")
    item = _item(board, "Fix item")
    with transaction(board):
        reports.add_fix(first, item, "hand")
        reports.add_fix(second, item, "plan")
    with transaction(board):
        same(field_feedback_ports(board), first, second)
    assert reports.get(second)["fixes"] == [item]
    assert [(r["key"], r["origin"]) for r in _fixes_with_origin(board, second)] == [(item, "plan")]
    assert [(r["key"], r["origin"]) for r in _fixes_with_origin(board, first)] == [(item, "hand")]


def test_same_onto_a_dismissed_one_is_refused(board):
    reports = SqliteReports(board)
    first = _add(reports, title="first")
    second = _add(reports, title="second")
    with transaction(board):
        reports.update(second, status="dismissed", reason="not ours")
    with pytest.raises(BoardError, match=f"{second} is already dismissed"):
        same(field_feedback_ports(board), first, second)
    assert reports.get(first)["status"] == "new"
