import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_history_returns_events_in_order(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        set_fields(p, "OMI-1", "main", title="T2")
    events = history(p, "OMI-1")
    assert [(e["field"], e["actor"], e["old"], e["new"]) for e in events] == [
        ("created", "main", None, "T"), ("title", "main", "T", "T2"),
    ]
    assert all(e["at"] for e in events)


def test_history_unknown_item_raises(board):
    conn, p = board
    with pytest.raises(BoardError):
        history(p, "OMI-9")
