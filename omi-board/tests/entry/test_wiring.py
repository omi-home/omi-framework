import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.adapters.sqlite_items import SqliteItems
from omi_board.items.adapters.template_files import TemplateFiles
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def conn(tmp_path):
    board = open_board(make_root(tmp_path))
    yield board
    board.close()


def test_items_ports_binds_sqlite(conn):
    ports = items_ports(conn)
    assert isinstance(ports.items, SqliteItems)
    assert isinstance(ports.templates, TemplateFiles)
    assert hasattr(ports.locks, "unlock")
    assert not hasattr(ports.templates, "root")
    with transaction(conn):
        add_item(ports, "OMI", "task", "T")
        assert ports.locks.unlock("OMI-1", "main") == []
