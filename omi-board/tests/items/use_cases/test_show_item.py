import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.show_item import get_item, item_dict
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_get_item_and_item_dict(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T", body="hello", risk="high")
    row = get_item(p, "OMI-1")
    assert row["title"] == "T"
    data = item_dict(p, row)
    assert (data["key"], data["kind"], data["effective_level"], data["files"]) == ("OMI-1", "task", "high", [])
    assert "body" not in data
    assert item_dict(p, row, full=True)["body"] == "hello"


def test_get_item_unknown_raises(board):
    conn, p = board
    with pytest.raises(BoardError) as exc:
        get_item(p, "OMI-9")
    assert str(exc.value) == "unknown item OMI-9"
