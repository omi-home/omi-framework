import pytest
from helpers import make_root

from omi_board.entry.wiring import milestones_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.milestones.use_cases.add_milestone import add_milestone
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, milestones_ports(conn)
    conn.close()


def test_add_milestone_returns_counts_and_rejects_duplicate(board):
    conn, p = board
    with transaction(conn):
        created = add_milestone(p, "v0.1.0", "2026-12-31")
    assert created == {"name": "v0.1.0", "due_date": "2026-12-31", "state": "open",
                       "open_items": 0, "done_items": 0}
    with transaction(conn), pytest.raises(BoardError) as exc:
        add_milestone(p, "v0.1.0", None)
    assert str(exc.value) == "milestone v0.1.0 already exists"


def test_add_milestone_rejects_bad_due_date(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        add_milestone(p, "v2", "next week")
    assert str(exc.value) == "due date 'next week' must be YYYY-MM-DD"


def test_add_milestone_counts_cancelled_as_closed(board):
    conn, p = board
    from omi_board.entry.wiring import items_ports
    ip = items_ports(conn)
    with transaction(conn):
        add_milestone(p, "v0.2.0", None)
        add_item(ip, "OMI", "task", "A")
        add_item(ip, "OMI", "task", "B")
        set_fields(ip, "OMI-1", "main", milestone="v0.2.0")
        set_fields(ip, "OMI-2", "main", milestone="v0.2.0")
        set_fields(ip, "OMI-1", "main", reason="dropped", status="cancelled")
        from omi_board.milestones.use_cases.list_milestones import list_milestones
        (ms,) = list_milestones(p)
    assert (ms["open_items"], ms["done_items"]) == (1, 1)
