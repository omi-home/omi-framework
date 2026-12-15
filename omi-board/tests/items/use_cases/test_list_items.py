import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.list_items import list_items
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_list_items_filters(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "A", repo="sandbox/api")
        add_item(p, "OMI", "bug", "B")
        set_fields(p, "OMI-2", "main", assignee="eng-1")
    assert [r["key"] for r in list_items(p)] == ["OMI-1", "OMI-2"]
    assert [r["key"] for r in list_items(p, kind="bug")] == ["OMI-2"]
    assert [r["key"] for r in list_items(p, assignee="eng-1")] == ["OMI-2"]
    assert [r["key"] for r in list_items(p, repo="sandbox/api")] == ["OMI-1"]
    assert list_items(p, kind="epic") == []
