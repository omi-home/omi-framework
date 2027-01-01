import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def test_set_fields_changes_and_logs_only_changes(board):
    conn, p = board
    _add(board, "task", "T")
    with transaction(conn):
        changed = set_fields(p, "OMI-1", "main", title="T", risk="high")
    assert changed == ["risk"]
    assert [(e["field"], e["old"], e["new"]) for e in history(p, "OMI-1")] == [
        ("created", None, "T"), ("risk", None, "high"),
    ]


def test_set_fields_cancel_without_reason_at_running_reports_reason_first(board):
    conn, p = board
    _add(board, "task", "T")
    with transaction(conn):
        set_fields(p, "OMI-1", "main", stage="running")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-1", "main", status="cancelled")
    assert str(exc.value) == "OMI-1: cancelled needs a reason (--reason <text>)"
    assert get_item(p, "OMI-1")["status"] == "in_progress"


def test_set_fields_cancel_with_reason_at_running_reports_active_guard(board):
    conn, p = board
    _add(board, "task", "T")
    with transaction(conn):
        set_fields(p, "OMI-1", "main", stage="running")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-1", "main", reason="dropped", status="cancelled")
    assert "cannot cancel while the squad works on it (stage running)" in str(exc.value)


def test_set_fields_keeps_a_parent_that_stays(board):
    conn, p = board
    parent = _add(board, "task", "P")
    item = _add(board, "task", "S", parent=parent)
    with transaction(conn):
        conn.execute("UPDATE items SET stage='gate', status='in_review' WHERE key=?", (parent,))
    with transaction(conn):
        assert set_fields(p, item, "main", parent=parent) == []


def test_set_fields_refuses_an_item_with_a_child_under_a_task(board):
    conn, p = board
    parent = _add(board, "task", "P")
    item = _add(board, "task", "I")
    _add(board, "task", "C", parent=item)
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, item, "main", parent=parent)
    assert str(exc.value) == f"{item} has sub-tasks: only one level is allowed"


def test_set_fields_parent_onto_epic_with_task(board):
    conn, p = board
    _add(board, "epic", "E")
    _add(board, "task", "T")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-2", "main", parent="OMI-1")
    assert str(exc.value) == (
        "a task cannot be in epic OMI-1: an epic holds only feature, nfr, change; "
        "put it under one of those"
    )


def test_set_fields_parent_on_an_epic(board):
    conn, p = board
    _add(board, "feature", "F")
    _add(board, "epic", "E")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-2", "main", parent="OMI-1")
    assert str(exc.value) == "an epic cannot have a parent"


def test_set_fields_rejects_unknown_field_and_self_parent(board):
    conn, p = board
    _add(board, "task", "T")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-1", "main", nonsense="x")
    assert str(exc.value) == "unknown field nonsense"
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-1", "main", parent="OMI-1")
    assert str(exc.value) == "OMI-1 cannot be its own parent"


def test_set_fields_refuses_in_qc_on_a_task(board):
    conn, p = board
    _add(board, "task", "T")
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_fields(p, "OMI-1", "main", status="in_qc")
    assert str(exc.value) == "status 'in_qc' must be one of todo|in_progress|in_review|done|blocked|cancelled"


def test_set_fields_allows_in_qc_on_a_feature(board):
    conn, p = board
    _add(board, "feature", "F")
    with transaction(conn):
        assert set_fields(p, "OMI-1", "main", status="in_qc") == ["status"]
    assert get_item(p, "OMI-1")["status"] == "in_qc"


def test_a_groups_status_cannot_be_set(board):
    conn, p = board
    group = _add(board, "task", "G")
    _add(board, "task", "S", parent=group)
    for fields in ({"status": "done"}, {"status": "in_progress"}, {"stage": "ready"}):
        with transaction(conn), pytest.raises(BoardError) as exc:
            set_fields(p, group, "main", **fields)
        assert str(exc.value) == f"{group} has sub-tasks: its status follows them"


def test_a_cancelled_group_can_be_opened_again(board):
    conn, p = board
    feature = _add(board, "feature", "F")
    group = _add(board, "bug", "B", parent=feature)
    a = _add(board, "task", "A", parent=group)
    b = _add(board, "task", "C", parent=group)
    with transaction(conn):
        set_fields(p, group, "main", status="cancelled", reason="dropped")
        set_fields(p, a, "main", status="done")
        set_fields(p, group, "main", status="todo")
    assert get_item(p, group)["status"] == "in_progress"
    with transaction(conn):
        set_fields(p, b, "main", status="cancelled", reason="dropped")
        conn.execute("UPDATE items SET plan_path='docs/plans/p.md', status='done', plan_review='clean',"
                     " plan_review_findings=0 WHERE key=?", (feature,))
        set_fields(p, group, "main", status="cancelled", reason="dropped")
        set_fields(p, group, "main", status="todo")
    assert get_item(p, group)["status"] == "done"
    assert (get_item(p, feature)["status"], get_item(p, feature)["plan_review"]) == ("done", "clean")
