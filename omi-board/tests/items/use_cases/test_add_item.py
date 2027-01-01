import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def test_add_item_creates_and_logs(board):
    conn, p = board
    with transaction(conn):
        assert add_item(p, "OMI", "task", "First") == "OMI-1"
        assert add_item(p, "OMI", "bug", "Second", priority="p1", risk="high") == "OMI-2"
    events = [e["field"] for e in history(p, "OMI-1")]
    assert events == ["created"]


def test_add_item_rejects_bad_kind_and_priority(board):
    conn, p = board
    with transaction(conn), pytest.raises(BoardError):
        add_item(p, "OMI", "nope", "x")
    with transaction(conn), pytest.raises(BoardError):
        add_item(p, "OMI", "task", "x", priority="p9")


def test_a_sub_task_gets_the_repo_of_its_parent(board):
    conn, p = board
    with transaction(conn):
        bug = add_item(p, "OMI", "bug", "B", repo="sandbox/api")
        sub = add_item(p, "OMI", "task", "S", parent=bug)
        own = add_item(p, "OMI", "task", "S2", parent=bug, repo="sandbox/other")
        feature = add_item(p, "OMI", "feature", "F", repo="sandbox/api")
        child = add_item(p, "OMI", "task", "T", parent=feature)
        assert p.items.get_item(sub)["repo_path"] == "sandbox/api"
        assert p.items.get_item(own)["repo_path"] == "sandbox/other"
        assert p.items.get_item(child)["repo_path"] is None


def test_add_item_parent_rules(board):
    conn, p = board
    with transaction(conn):
        add_item(p, "OMI", "epic", "E")
        assert add_item(p, "OMI", "feature", "F", parent="OMI-1") == "OMI-2"
        with pytest.raises(BoardError) as exc:
            add_item(p, "OMI", "task", "T", parent="OMI-1")
        assert str(exc.value) == (
            "a task cannot be in epic OMI-1: an epic holds only feature, nfr, change; "
            "put it under one of those"
        )
        with pytest.raises(BoardError) as exc:
            add_item(p, "OMI", "epic", "E2", parent="OMI-2")
        assert str(exc.value) == "an epic cannot have a parent"
