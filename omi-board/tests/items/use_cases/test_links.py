import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.links import add_link, remove_link
from omi_board.items.use_cases.show_item import get_item, item_dict
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_add_and_remove_link(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        assert add_link(p, "OMI-1", "spec", "docs/specs/x.md", "main") is True
        assert add_link(p, "OMI-1", "spec", "docs/specs/x.md", "main") is False
        assert item_dict(p, get_item(p, "OMI-1"))["links"] == [{"kind": "spec", "target": "docs/specs/x.md"}]
        assert remove_link(p, "OMI-1", "spec", "docs/specs/x.md", "main") is True
        assert remove_link(p, "OMI-1", "spec", "docs/specs/x.md", "main") is False
    fields = [(e["field"], e["old"], e["new"]) for e in history(p, "OMI-1")]
    assert ("link", None, "spec:docs/specs/x.md") in fields
    assert ("link", "spec:docs/specs/x.md", None) in fields


def test_add_link_rejects_bad_kind(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        with pytest.raises(BoardError):
            add_link(p, "OMI-1", "wiki", "x", "main")
