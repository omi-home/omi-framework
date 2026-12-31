import pytest
from helpers import make_root

from omi_board.coordination.adapters.sqlite_coordination import SqliteCoordination
from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_files import set_files
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    ip = items_ports(conn)
    with transaction(conn):
        add_item(ip, "OMI", "task", "Alpha")
        set_files(ip, "OMI-1", [("modify", "a.py")], "main")
    yield conn
    conn.close()


def test_sqlite_coordination_locks_queue_and_files(board):
    repo = SqliteCoordination(board)
    with transaction(board):
        item_id = items_ports(board).items.get_item("OMI-1")["id"]
        assert repo.items_files_of(item_id) == ["a.py"]
        assert repo.lock_holder("", "a.py", item_id) is None
        assert repo.insert_lock(item_id, "", "a.py")
        assert repo.lock_holder("", "a.py", 999) == "OMI-1"
        assert repo.locked_paths(item_id) == ["a.py"]
        assert repo.all_locks() == [{"repo": "", "path": "a.py", "key": "OMI-1"}]
        assert repo.delete_locks(item_id) == 1

        assert repo.queued_row(item_id) is None
        repo.insert_queue(item_id)
        assert repo.queued_row(item_id)["state"] == "queued"
        assert repo.merging_exists() is False
        assert repo.oldest_queued() is not None
        repo.set_queue_state(repo.queued_row(item_id)["id"], "merging")
        assert repo.merging_exists() is True
        assert repo.queue_list() == [{"position": 1, "key": "OMI-1", "state": "merging"}]
        assert repo.delete_queue(repo.queued_row(item_id)["id"]) == 1

        # signs of life: upsert per item, read by key, delete by item id
        repo.upsert_live_sign(item_id, "working", "2026-12-25T10:00:00.000Z")
        assert repo.live_signs() == [{"key": "OMI-1", "state": "working", "at": "2026-12-25T10:00:00.000Z",
                                      "done": None, "total": None}]
        repo.upsert_live_sign(item_id, "waiting_slot", "2026-12-25T10:00:30.000Z", 14, 36)   # replaces, never a second row
        assert repo.live_signs() == [{"key": "OMI-1", "state": "waiting_slot", "at": "2026-12-25T10:00:30.000Z",
                                      "done": 14, "total": 36}]
        assert repo.delete_live_sign(item_id) == 1
        assert repo.delete_live_sign(item_id) == 0   # already gone: no error
        assert repo.live_signs() == []


def test_items_files_of_leaves_out_run_only_files(board):
    with transaction(board):
        ip = items_ports(board)
        set_files(ip, "OMI-1", [("modify", "a.py"), ("test", "t.py")], "main", run_only=["t.py"])
        assert SqliteCoordination(board).items_files_of(ip.items.get_item("OMI-1")["id"]) == ["a.py"]
