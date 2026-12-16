"""plans.use_cases.board_has_items: any item on the board at all."""
import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports, plans_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.plans.use_cases.board_has_items import has_items
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def conn(tmp_path):
    board = open_board(make_root(tmp_path))
    yield board
    board.close()


def test_has_items_false_on_empty_board_and_true_after_item(conn):
    # Catches: import-plan backing up an empty board, or skipping the backup once items exist.
    assert has_items(plans_ports(conn)) is False
    with transaction(conn):
        add_item(items_ports(conn), "OMI", "task", "A", repo="r")
    assert has_items(plans_ports(conn)) is True
