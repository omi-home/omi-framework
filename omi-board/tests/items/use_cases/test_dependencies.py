import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.dependencies import add_dependency, remove_dependency
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.show_item import get_item, item_dict
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_add_and_remove_dependency(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "A")
        add_item(p, "OMI", "task", "B")
        assert add_dependency(p, "OMI-1", "OMI-2", "main") is True
        assert add_dependency(p, "OMI-1", "OMI-2", "main") is False
        assert item_dict(p, get_item(p, "OMI-1"))["depends_on"] == ["OMI-2"]
        assert remove_dependency(p, "OMI-1", "OMI-2", "main") is True
        assert remove_dependency(p, "OMI-1", "OMI-2", "main") is False
        assert item_dict(p, get_item(p, "OMI-1"))["depends_on"] == []
    fields = [(e["field"], e["old"], e["new"]) for e in history(p, "OMI-1")]
    assert ("depends_on", None, "OMI-2") in fields
    assert ("depends_on", "OMI-2", None) in fields


def test_dependency_cycle_and_self_refused(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "A")
        add_item(p, "OMI", "task", "B")
        add_item(p, "OMI", "task", "C")
        add_dependency(p, "OMI-1", "OMI-2", "main")
        add_dependency(p, "OMI-2", "OMI-3", "main")
        with pytest.raises(BoardError) as exc:
            add_dependency(p, "OMI-3", "OMI-1", "main")
        assert str(exc.value) == "dependency cycle: OMI-3 -> OMI-1 -> OMI-2 -> OMI-3"
        with pytest.raises(BoardError) as exc:
            add_dependency(p, "OMI-1", "OMI-1", "main")
        assert str(exc.value) == "OMI-1 cannot depend on itself"
