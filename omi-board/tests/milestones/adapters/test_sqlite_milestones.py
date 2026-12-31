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


def test_sqlite_milestones_require_unknown_raises(conn):
    repo = SqliteMilestones(conn)
    with pytest.raises(BoardError, match="unknown milestone nope"):
        repo.require("nope")


def test_counts_leave_moved_items_out(conn):
    from omi_board.shared.adapters.sqlite.connection import transaction
    repo = SqliteMilestones(conn)
    with transaction(conn):
        repo.insert_milestone("v1", "2026-12-31")
        mid = repo.row_of("v1")["id"]
        for number, status in ((1, "todo"), (2, "done"), (3, "cancelled")):
            conn.execute("INSERT INTO items(project_id, number, key, kind, title, status, milestone_id)"
                         " VALUES (1,?,?, 'task', ?,?,?)", (number, f"OMI-{number}", f"Item {number}", status, mid))
        assert repo.counts(mid) == (2, 3)
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Item 1', 'body', 1)")
    assert repo.counts(mid) == (2, 2)
    assert (repo.milestone_dict(repo.row_of("v1"))["open_items"],
            repo.milestone_dict(repo.row_of("v1"))["done_items"]) == (0, 2)
