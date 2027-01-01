import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_set_files_replaces_dedupes_and_logs(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        assert set_files(p, "OMI-1", [("create", "a.py"), ("modify", "a.py"), ("test", "b.py")], "main") is True
        assert set_files(p, "OMI-1", [("create", "a.py"), ("test", "b.py")], "main") is False
        assert [(r[0], r[1]) for r in p.items.files_of(1)] == [("create", "a.py"), ("test", "b.py")]


def test_set_files_rejects_bad_action(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        with pytest.raises(BoardError):
            set_files(p, "OMI-1", [("delete", "a.py")], "main")


def test_set_files_sees_a_change_of_run_only(board):
    conn, p = board
    files = [("modify", "a.py"), ("test", "b.py")]
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
        assert set_files(p, "OMI-1", files, "main") is True
        assert set_files(p, "OMI-1", files, "main", run_only=["b.py"]) is True
        assert [tuple(r) for r in p.items.files_of(1)] == [("modify", "a.py", 0), ("test", "b.py", 1)]
        assert set_files(p, "OMI-1", files, "main", run_only=["b.py"]) is False
        assert set_files(p, "OMI-1", files, "main") is True
        assert [tuple(r) for r in p.items.files_of(1)] == [("modify", "a.py", 0), ("test", "b.py", 0)]
