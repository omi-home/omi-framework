import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports, milestones_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.milestones.use_cases.add_milestone import add_milestone
from omi_board.milestones.use_cases.list_milestones import list_milestones
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, milestones_ports(conn)
    conn.close()


def test_list_milestones_orders_and_counts(board):
    conn, p = board
    ip = items_ports(conn)
    with transaction(conn):
        add_milestone(p, "v0.1.0", "2026-12-31")
        add_item(ip, "OMI", "task", "A")
        add_item(ip, "OMI", "task", "B")
        set_fields(ip, "OMI-1", "main", milestone="v0.1.0")
        set_fields(ip, "OMI-2", "main", milestone="v0.1.0")
        set_fields(ip, "OMI-2", "main", stage="done")
    (ms,) = list_milestones(p)
    assert (ms["name"], ms["due_date"], ms["state"], ms["open_items"], ms["done_items"]) == (
        "v0.1.0", "2026-12-31", "open", 1, 1)


def test_list_milestones_counts_cancelled_as_closed(board):
    conn, p = board
    ip = items_ports(conn)
    with transaction(conn):
        add_milestone(p, "v0.2.0", None)
        add_item(ip, "OMI", "task", "A")
        add_item(ip, "OMI", "task", "B")
        set_fields(ip, "OMI-1", "main", milestone="v0.2.0")
        set_fields(ip, "OMI-2", "main", milestone="v0.2.0")
        set_fields(ip, "OMI-1", "main", reason="dropped", status="cancelled")
        (ms,) = list_milestones(p)
    assert (ms["open_items"], ms["done_items"]) == (1, 1)


def test_list_milestones_empty(board):
    conn, p = board
    assert list_milestones(p) == []
