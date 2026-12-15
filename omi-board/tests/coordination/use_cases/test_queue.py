import pytest
from helpers import make_root

from omi_board.coordination.use_cases.queue import queue_add, queue_done, queue_list, queue_next, queue_requeue
from omi_board.entry.wiring import coordination_ports, items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    ip, cp = items_ports(conn), coordination_ports(conn)
    with transaction(conn):
        for title in ("A", "B", "C"):
            add_item(ip, "OMI", "task", title)
    yield conn, ip, cp
    conn.close()


def test_queue_order_and_requeue(board):
    conn, ip, cp = board
    with transaction(conn):
        for k in ("OMI-1", "OMI-2", "OMI-3"):
            queue_add(cp, k, "main")
        with pytest.raises(BoardError) as exc:
            queue_add(cp, "OMI-1", "main")
        assert str(exc.value) == "OMI-1 is already in the merge queue"
        assert queue_next(cp, "main") == "OMI-1"
        assert queue_next(cp, "main") is None  # one merging at a time
        queue_requeue(cp, "OMI-1", "main")
        assert [q["key"] for q in queue_list(cp)] == ["OMI-2", "OMI-3", "OMI-1"]
    with transaction(conn):
        assert queue_next(cp, "main") == "OMI-2"
        queue_done(cp, "OMI-2", "main")
    assert [(q["position"], q["key"], q["state"]) for q in queue_list(cp)] == [
        (1, "OMI-3", "queued"), (2, "OMI-1", "queued")]
    with transaction(conn):
        assert queue_next(cp, "main") == "OMI-3"
        queue_done(cp, "OMI-3", "main")
        assert queue_next(cp, "main") == "OMI-1"
        queue_done(cp, "OMI-1", "main")
        assert queue_next(cp, "main") is None
    assert "queue" in [e["field"] for e in history(ip, "OMI-1")]


def test_queue_unknown_item_errors(board):
    conn, ip, cp = board
    with transaction(conn), pytest.raises(BoardError):
        queue_add(cp, "OMI-9", "main")
    with transaction(conn), pytest.raises(BoardError) as exc:
        queue_done(cp, "OMI-1", "main")
    assert str(exc.value) == "OMI-1 is not in the merge queue"
