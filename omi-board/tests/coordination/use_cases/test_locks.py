import pytest
from helpers import make_root

from omi_board.coordination.use_cases.locks import lock, locks, unlock
from omi_board.entry.wiring import coordination_ports, items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    ip, cp = items_ports(conn), coordination_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha")
        add_item(ip, "OMI", "task", "Beta")
        set_files(ip, "OMI-1", [("modify", "a.py"), ("modify", "b.py")], "main")
        set_files(ip, "OMI-2", [("modify", "b.py")], "main")
    yield conn, ip, cp
    conn.close()


def test_lock_all_or_nothing(board):
    conn, ip, cp = board
    with transaction(conn):
        assert lock(cp, "OMI-1", "main") == ["a.py", "b.py"]
        with pytest.raises(BoardError) as exc:
            lock(cp, "OMI-2", "main")
        assert "b.py (OMI-1)" in str(exc.value)
        assert lock(cp, "OMI-1", "main") == ["a.py", "b.py"]  # already held by itself: fine
    assert {(l["path"], l["key"]) for l in locks(cp)} == {("a.py", "OMI-1"), ("b.py", "OMI-1")}


def test_unlock_releases_and_returns_paths(board):
    conn, ip, cp = board
    with transaction(conn):
        lock(cp, "OMI-1", "main")
        assert unlock(cp, "OMI-1", "main") == ["a.py", "b.py"]
        assert lock(cp, "OMI-2", "main") == ["b.py"]
    assert locks(cp) == [{"repo": "", "path": "b.py", "key": "OMI-2"}]


def test_lock_same_path_in_another_repo_is_free(board):
    conn, ip, cp = board
    with transaction(conn):
        set_fields(ip, "OMI-2", "main", repo="web")
        lock(cp, "OMI-1", "main")
        assert lock(cp, "OMI-2", "main") == ["b.py"]


def test_two_items_that_only_run_a_file_lock_together(board):
    conn, ip, cp = board
    with transaction(conn):
        set_files(ip, "OMI-1", [("modify", "a.py"), ("test", "t.py")], "main", run_only=["t.py"])
        set_files(ip, "OMI-2", [("modify", "b.py"), ("test", "t.py")], "main", run_only=["t.py"])
        assert lock(cp, "OMI-1", "main") == ["a.py"]
        assert lock(cp, "OMI-2", "main") == ["b.py"]


def test_an_item_that_edits_a_file_locks_beside_one_that_runs_it(board):
    conn, ip, cp = board
    with transaction(conn):
        set_files(ip, "OMI-1", [("test", "t.py")], "main")
        set_files(ip, "OMI-2", [("test", "t.py")], "main", run_only=["t.py"])
        assert lock(cp, "OMI-1", "main") == ["t.py"]
        assert lock(cp, "OMI-2", "main") == []
