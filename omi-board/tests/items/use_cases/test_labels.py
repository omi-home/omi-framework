import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.labels import add_label, remove_label
from omi_board.items.use_cases.show_item import get_item, item_dict
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_add_and_remove_label(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        assert add_label(p, "OMI-1", "ui", "main") is True
        assert add_label(p, "OMI-1", "ui", "main") is False
        assert item_dict(p, get_item(p, "OMI-1"))["labels"] == ["ui"]
        assert remove_label(p, "OMI-1", "ui", "main") is True
        assert remove_label(p, "OMI-1", "ui", "main") is False
        assert item_dict(p, get_item(p, "OMI-1"))["labels"] == []
    fields = [(e["field"], e["old"], e["new"]) for e in history(p, "OMI-1")]
    assert ("label", None, "ui") in fields
    assert ("label", "ui", None) in fields
