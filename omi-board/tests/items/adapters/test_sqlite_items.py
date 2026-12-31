import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.adapters.sqlite_items import SqliteItems
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, SqliteItems(conn), items_ports(conn)
    conn.close()


def test_repo_queries(board):
    conn, repo, p = board
    with transaction(conn):
        assert repo.next_number() == 1
        item_id = repo.insert_item({
            "project_id": 1, "number": 1, "key": "OMI-1", "kind": "task", "title": "T",
            "body": "", "priority": "p2", "risk": None, "repo_path": None, "parent_item_id": None,
        })
        assert item_id == 1
        assert repo.next_number() == 2
        assert repo.get_item("OMI-1")["title"] == "T"
        assert repo.key_of(1) == "OMI-1"
        with pytest.raises(BoardError):
            repo.get_item("OMI-9")
        repo.log_event(1, "main", "created", None, "T")
        assert [r["field"] for r in repo.history(1)] == ["created"]
        repo.replace_files(1, [("create", "a.py")])
        assert [(r[0], r[1]) for r in repo.files_of(1)] == [("create", "a.py")]
        repo.update_item(1, {"title": "T2"})
        assert repo.get_item("OMI-1")["title"] == "T2"
        assert [r["key"] for r in repo.list_items(kind="task")] == ["OMI-1"]
        assert repo.item_dict(repo.get_item("OMI-1"))["files"] == [{"action": "create", "path": "a.py"}]
        assert repo.queue_state(1) is None
        assert repo.delete_queued(1) is False
        assert repo.dependent_open_keys(1) == []
        assert repo.add_label(1, "ui", False) is True
        assert repo.item_dict(repo.get_item("OMI-1"))["labels"] == ["ui"]
        assert repo.add_label(1, "ui", True) is True
        assert repo.add_link(1, "spec", "docs/x.md", False) is True
        assert repo.item_dict(repo.get_item("OMI-1"))["links"] == [{"kind": "spec", "target": "docs/x.md"}]
        assert repo.add_link(1, "spec", "docs/x.md", True) is True
        second = repo.insert_item({
            "project_id": 1, "number": 2, "key": "OMI-2", "kind": "task", "title": "U",
            "body": "", "priority": "p2", "risk": None, "repo_path": None, "parent_item_id": None,
        })
        assert repo.add_dependency(1, second, False) is True
        assert repo.dependencies(1) == [second]
        assert repo.add_dependency(1, second, True) is True
        assert repo.dependencies(1) == []
        with pytest.raises(BoardError):
            repo.milestone_id("nope")


def test_wiring_ports_use_the_same_repo(board):
    conn, repo, p = board
    assert isinstance(p.items, SqliteItems)
    with transaction(conn):
        add_item(p, "OMI", "task", "T")
    assert repo.key_of(1) == "OMI-1"


def test_child_statuses(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "feature", "F")
        add_item(p, "OMI", "task", "T", parent="OMI-1")
    assert repo.child_statuses(1) == ["todo"]
    assert repo.child_statuses(2) == []


def test_moved_items_leave_lists_and_child_statuses_but_keep_get_and_history(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "feature", "F")
        add_item(p, "OMI", "task", "Moved", parent="OMI-1")
        add_item(p, "OMI", "task", "Kept")
        item_id = repo.get_item("OMI-2")["id"]
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Moved', 'body', ?)", (item_id,))
    assert [r["key"] for r in repo.list_items()] == ["OMI-1", "OMI-3"]
    assert repo.child_statuses(1) == []
    assert repo.get_item("OMI-2")["title"] == "Moved"
    assert [r["field"] for r in repo.history(item_id)] == ["created"]
    from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
    assert SqliteReports(conn).former_of(item_id) == "FB-1"
    assert SqliteReports(conn).former_of(repo.get_item("OMI-3")["id"]) is None
