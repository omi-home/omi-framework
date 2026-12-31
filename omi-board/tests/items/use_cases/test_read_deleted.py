"""items/use_cases/read_deleted.py: reading the record of deleted items through the ports."""
import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.delete_items import delete_items
from omi_board.items.use_cases.read_deleted import get_deleted, list_deleted
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_get_deleted_and_list_deleted(board):
    conn, p = board
    assert get_deleted(p, "OMI-1") is None
    assert list_deleted(p) == []
    with transaction(conn):
        add_item(p, "OMI", "task", "A")
        add_item(p, "OMI", "task", "B")
        set_fields(p, "OMI-1", "main", status="cancelled", reason="dropped")
        set_fields(p, "OMI-2", "main", status="cancelled", reason="dropped")
    assert delete_items(p, ["OMI-1"], False, "first", "main") == ["OMI-1"]
    assert delete_items(p, ["OMI-2"], False, "second", "main") == ["OMI-2"]
    row = get_deleted(p, "OMI-1")
    assert (row["key"], row["kind"], row["title"], row["reason"], row["actor"]) == \
           ("OMI-1", "task", "A", "first", "main")
    assert [r["key"] for r in list_deleted(p)] == ["OMI-2", "OMI-1"]
