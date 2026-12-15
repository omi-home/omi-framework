import pytest
from helpers import make_root

from omi_board.entry.wiring import milestones_ports
from omi_board.milestones.use_cases.add_milestone import add_milestone
from omi_board.milestones.use_cases.close_milestone import close_milestone
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, milestones_ports(conn)
    conn.close()


def test_close_milestone_sets_state(board):
    conn, p = board
    with transaction(conn):
        add_milestone(p, "v0.1.0", None)
        closed = close_milestone(p, "v0.1.0")
    assert closed["state"] == "closed"


def test_close_unknown_milestone_rejected(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        close_milestone(p, "nope")
    assert str(exc.value) == "unknown milestone nope"
