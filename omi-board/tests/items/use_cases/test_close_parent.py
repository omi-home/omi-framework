import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def _set(board, key, **f):
    conn, p = board
    with transaction(conn):
        set_fields(p, key, "main", **f)


def _status(board, key):
    return get_item(board[1], key)["status"]


def _feature(board, n=2):
    f = _add(board, "feature", "F")
    return f, [_add(board, "task", f"T{i}", parent=f) for i in range(n)]


def test_last_child_done_closes_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="done")
    assert _status(board, f) == "done"
    events = history(board[1], f)
    assert any((e["actor"], e["field"], e["old"], e["new"]) == ("board", "status", "todo", "done") for e in events)


def test_one_open_child_keeps_feature_open(board):
    f, (a, _) = _feature(board)
    _set(board, a, status="done")
    assert _status(board, f) == "todo"


def test_cancelled_child_counts_as_closed(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="cancelled", reason="no")
    assert _status(board, f) == "done"


def test_new_child_reopens_done_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="done")
    _add(board, "task", "T3", parent=f)
    assert _status(board, f) == "todo"


def test_cancelled_feature_untouched(board):
    f, (a,) = _feature(board, 1)
    _set(board, f, status="cancelled", reason="no")
    _set(board, a, status="done")
    assert _status(board, f) == "cancelled"


def test_feature_left_without_children_untouched(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, parent=None)
    assert _status(board, f) == "todo"


def test_task_moved_under_done_feature_reopens_it(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, status="done")
    assert _status(board, f) == "done"
    other = _add(board, "task", "Loose")
    _set(board, other, parent=f)
    assert _status(board, f) == "todo"


def test_last_open_child_moved_out_closes_old_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, parent=None)
    assert _status(board, f) == "done"


def test_done_child_back_to_todo_reopens_feature(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, status="done")
    assert _status(board, f) == "done"
    _set(board, a, status="in_progress")
    assert _status(board, f) == "todo"
