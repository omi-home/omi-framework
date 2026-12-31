import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.set_plan_review import set_plan_review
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


def _plan(board, key):
    conn, _ = board
    with transaction(conn):
        conn.execute("UPDATE items SET plan_path='docs/plans/p.md' WHERE key=?", (key,))


def _row(board, key):
    return get_item(board[1], key)


def test_open_records_state_and_findings_in_item_and_history(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn):
        assert set_plan_review(p, f, "open", 2, "squad") == ["plan_review"]
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == ("open", 2)
    assert p.items.item_dict(row)["plan_review"] == {"state": "open", "findings": 2}
    events = [e for e in history(p, f) if e["field"] == "plan_review"]
    assert [(e["actor"], e["old"], e["new"]) for e in events] == [
        ("squad", None, "open (2 findings)"),
    ]


def test_running_then_clean_leaves_findings_null(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn):
        assert set_plan_review(p, f, "running", None, "squad") == ["plan_review"]
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == ("running", None)
    with transaction(conn):
        assert set_plan_review(p, f, "clean", None, "squad") == ["plan_review"]
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == ("clean", None)


def test_none_clears_the_plan_review(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn):
        set_plan_review(p, f, "open", 2, "squad")
    with transaction(conn):
        assert set_plan_review(p, f, None, None, "main") == ["plan_review"]
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == (None, None)
    assert history(p, f)[-1]["new"] is None


def test_same_plan_review_again_changes_nothing_and_logs_nothing(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn):
        set_plan_review(p, f, "open", 2, "squad")
    before = len(history(p, f))
    with transaction(conn):
        assert set_plan_review(p, f, "open", 2, "squad") == []
    assert len(history(p, f)) == before


def test_parent_without_plan_and_task_are_refused(board):
    f = _add(board, "feature", "F")
    t = _add(board, "task", "T")
    _plan(board, t)
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_plan_review(p, f, "running", None, "squad")
    assert str(exc.value) == f"{f} has no plan"
    with transaction(conn), pytest.raises(BoardError) as exc:
        set_plan_review(p, t, "running", None, "squad")
    assert str(exc.value) == f"{t} has no plan"


def test_findings_only_with_open_and_required_for_open(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn), pytest.raises(BoardError):
        set_plan_review(p, f, "clean", 2, "squad")
    with transaction(conn), pytest.raises(BoardError):
        set_plan_review(p, f, "open", None, "squad")
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == (None, None)


def test_unknown_state_and_negative_findings_are_refused(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    conn, p = board
    with transaction(conn), pytest.raises(BoardError):
        set_plan_review(p, f, "done", None, "squad")
    with transaction(conn), pytest.raises(BoardError):
        set_plan_review(p, f, "open", -1, "squad")
    row = _row(board, f)
    assert (row["plan_review"], row["plan_review_findings"]) == (None, None)


def test_new_child_clears_the_plan_review(board):
    f = _add(board, "feature", "F")
    _plan(board, f)
    t = _add(board, "task", "T", parent=f)
    conn, p = board
    with transaction(conn):
        set_fields(p, t, "main", status="done")
    assert _row(board, f)["status"] == "in_review"
    with transaction(conn):
        set_plan_review(p, f, "open", 2, "squad")
    _add(board, "bug", "B", parent=f)
    row = _row(board, f)
    assert (row["status"], row["plan_review"], row["plan_review_findings"]) == ("in_progress", None, None)
