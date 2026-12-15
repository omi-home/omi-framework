import pytest
from helpers import make_root

from omi_board.milestones.adapters.sqlite_milestones import SqliteMilestones
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def conn(tmp_path):
    board = open_board(make_root(tmp_path))
    yield board
    board.close()


def test_sqlite_milestones_round_trip(conn):
    repo = SqliteMilestones(conn)
    with transaction(conn):
        assert repo.row_of("nope") is None
        repo.insert_milestone("v0.1.0", "2026-12-31")
        assert repo.exists("v0.1.0")
        row = repo.row_of("v0.1.0")
        assert (row["name"], row["due_date"], row["state"]) == ("v0.1.0", "2026-12-31", "open")
        assert repo.counts(row["id"]) == (0, 0)
        assert repo.all_rows() and repo.all_rows()[0]["name"] == "v0.1.0"
        repo.close(row["id"])
        assert repo.row_of("v0.1.0")["state"] == "closed"


def test_sqlite_milestones_unknown_raises_via_use_case_path(conn):
    repo = SqliteMilestones(conn)
    with pytest.raises(BoardError, match="unknown milestone nope"):
        repo.require("nope")
