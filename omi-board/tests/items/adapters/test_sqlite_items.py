from unittest import mock

import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.adapters.sqlite_items import SqliteItems
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.delete_items import delete_items
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.plans.adapters.sqlite_plans import SqlitePlans
from omi_board.shared.adapters.sqlite import schema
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


def test_depends_on_leaves_out_a_moved_item(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "Moved")
        add_item(p, "OMI", "task", "Stays")
        add_item(p, "OMI", "task", "Dependent")
        moved_id = repo.get_item("OMI-1")["id"]
        stays_id = repo.get_item("OMI-2")["id"]
        dependent_id = repo.get_item("OMI-3")["id"]
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Moved', 'body', ?)", (moved_id,))
        repo.add_dependency(dependent_id, moved_id, False)
    assert repo.item_dict(repo.get_item("OMI-3"))["depends_on"] == []
    with transaction(conn):
        repo.add_dependency(dependent_id, stays_id, False)
    assert repo.item_dict(repo.get_item("OMI-3"))["depends_on"] == ["OMI-2"]
    with transaction(conn):
        repo.add_dependency(dependent_id, moved_id, True)
    assert repo.item_dict(repo.get_item("OMI-3"))["depends_on"] == ["OMI-2"]


def test_readiness_rows_in_two_queries_and_without_moved_items(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "feature", "F")
        add_item(p, "OMI", "task", "Moved", parent="OMI-1")
        add_item(p, "OMI", "task", "Blocker")
        add_item(p, "OMI", "task", "Dependent")
        moved_id, blocker_id, dependent_id = (repo.get_item(k)["id"] for k in ("OMI-2", "OMI-3", "OMI-4"))
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Moved', 'body', ?)", (moved_id,))
        repo.add_dependency(dependent_id, moved_id, False)
        repo.add_dependency(dependent_id, blocker_id, False)
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        rows = repo.readiness_rows()
    finally:
        conn.set_trace_callback(None)
    assert len(statements) == 2
    assert rows == [
        {"key": "OMI-1", "number": 1, "kind": "feature", "status": "todo", "stage": None,
         "parent": None, "depends_on": []},
        {"key": "OMI-3", "number": 3, "kind": "task", "status": "todo", "stage": None,
         "parent": None, "depends_on": []},
        {"key": "OMI-4", "number": 4, "kind": "task", "status": "todo", "stage": None,
         "parent": None, "depends_on": ["OMI-3"]},
    ]


def test_depends_on_leaves_out_a_report_moved_by_the_upgrade(tmp_path):
    root = make_root(tmp_path)
    with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:18]):
        conn = open_board(root)
    conn.execute("INSERT INTO items(project_id, number, key, kind, title, body, status, priority)"
                 " VALUES (1, 1, 'OMI-1', 'task', 'Open task', '', 'todo', 'p2')")
    conn.execute("INSERT INTO items(project_id, number, key, kind, title, body, status, priority)"
                 " VALUES (1, 2, 'OMI-2', 'bug', 'omi-board: old report', '', 'done', 'p2')")
    conn.execute("INSERT INTO item_labels(item_id, label) VALUES (2, 'field-feedback')")
    conn.execute("INSERT INTO item_dependencies(item_id, depends_on_item_id) VALUES (1, 2)")
    conn.commit()
    conn.close()
    conn = open_board(root)
    try:
        repo = SqliteItems(conn)
        assert conn.execute("SELECT key FROM feedback_reports WHERE former_item_id=2").fetchone()[0] == "FB-1"
        assert repo.item_dict(repo.get_item("OMI-1"))["depends_on"] == []
    finally:
        conn.close()


def test_next_number_stays_above_the_deleted_items(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "A")
        add_item(p, "OMI", "task", "B")
        set_fields(p, "OMI-2", "main", status="cancelled", reason="dropped")
    assert delete_items(p, ["OMI-2"], False, "dropped", "main") == ["OMI-2"]
    with transaction(conn):
        assert repo.next_number() == 3
        assert add_item(p, "OMI", "task", "C") == "OMI-3"
    assert [r["key"] for r in repo.list_items()] == ["OMI-1", "OMI-3"]


def test_get_item_names_the_date_of_a_deleted_key(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "A")
        set_fields(p, "OMI-1", "main", status="cancelled", reason="dropped")
    assert delete_items(p, ["OMI-1"], False, "dropped", "main") == ["OMI-1"]
    date = conn.execute("SELECT deleted_at FROM deleted_items WHERE key='OMI-1'").fetchone()[0][:10]
    with pytest.raises(BoardError) as exc:
        repo.get_item("OMI-1")
    assert str(exc.value) == f"unknown item OMI-1 (deleted {date})"
    with pytest.raises(BoardError) as exc:
        repo.get_item("OMI-9")
    assert str(exc.value) == "unknown item OMI-9"


def test_sub_tasks_leave_out_the_cancelled(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "G")
        add_item(p, "OMI", "task", "A", parent="OMI-1")
        add_item(p, "OMI", "task", "B", parent="OMI-1")
        add_item(p, "OMI", "task", "C", parent="OMI-1")
        set_fields(p, "OMI-3", "main", status="cancelled", reason="no")
    assert repo.item_dict(repo.get_item("OMI-1"))["sub_tasks"] == ["OMI-2", "OMI-4"]


def test_a_feature_has_no_sub_tasks_key(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "feature", "F")
        add_item(p, "OMI", "task", "A", parent="OMI-1")
    assert "sub_tasks" not in repo.item_dict(repo.get_item("OMI-1"))


def test_sub_tasks_leave_out_a_feedback_report(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "bug", "B")
        add_item(p, "OMI", "task", "A", parent="OMI-1")
        add_item(p, "OMI", "task", "Moved", parent="OMI-1")
        moved_id = repo.get_item("OMI-3")["id"]
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Moved', 'body', ?)", (moved_id,))
    assert repo.item_dict(repo.get_item("OMI-1"))["sub_tasks"] == ["OMI-2"]


def test_sub_tasks_in_the_order_of_the_plan(board):
    conn, repo, p = board
    plans = SqlitePlans(conn)
    with transaction(conn):
        add_item(p, "OMI", "task", "G")
        add_item(p, "OMI", "task", "A", parent="OMI-1")
        add_item(p, "OMI", "task", "B", parent="OMI-1")
        add_item(p, "OMI", "task", "C", parent="OMI-1")
        plans.mark_plan_task(repo.get_item("OMI-1")["id"], "docs/plans/p.md", 5)
        plans.mark_plan_task(repo.get_item("OMI-2")["id"], "docs/plans/p.md", "5.2")
        plans.mark_plan_task(repo.get_item("OMI-3")["id"], "docs/plans/p.md", "5.1")
    assert repo.item_dict(repo.get_item("OMI-1"))["plan_task_number"] == 5
    assert repo.item_dict(repo.get_item("OMI-2"))["plan_task_number"] == "5.2"
    assert repo.item_dict(repo.get_item("OMI-3"))["plan_task_number"] == "5.1"
    assert repo.item_dict(repo.get_item("OMI-1"))["sub_tasks"] == ["OMI-3", "OMI-2", "OMI-4"]


def test_has_own_runs(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "task", "G")
    gid = repo.get_item("OMI-1")["id"]
    run = "INSERT INTO agent_runs(item_id, slot, created_at) VALUES (?, 'eng-1', ?)"
    handed_over = "INSERT INTO item_events(item_id, actor, field, created_at) VALUES (?, 'split', 'handed_over', ?)"
    assert repo.has_own_runs(gid) is False
    with transaction(conn):
        conn.execute(run, (gid, "2027-01-01T00:00:01.000Z"))
    assert repo.has_own_runs(gid) is True
    with transaction(conn):
        conn.execute(handed_over, (gid, "2027-01-01T00:00:02.000Z"))
    assert repo.has_own_runs(gid) is False
    with transaction(conn):
        conn.execute(run, (gid, "2027-01-01T00:00:02.000Z"))
    assert repo.has_own_runs(gid) is False
    with transaction(conn):
        conn.execute(run, (gid, "2027-01-01T00:00:03.000Z"))
    assert repo.has_own_runs(gid) is True
    with transaction(conn):
        conn.execute(run, (gid, "2027-01-01T00:00:04.000Z"))
        conn.execute(handed_over, (gid, "2027-01-01T00:00:05.000Z"))
    assert repo.has_own_runs(gid) is False
    with transaction(conn):
        conn.execute(run, (gid, "2027-01-01T00:00:06.000Z"))
    assert repo.has_own_runs(gid) is True


def test_waiting_on(board):
    conn, repo, p = board
    with transaction(conn):
        add_item(p, "OMI", "feature", "F")
        add_item(p, "OMI", "task", "Y", parent="OMI-1")
        add_item(p, "OMI", "task", "G", parent="OMI-1")
        add_item(p, "OMI", "task", "S", parent="OMI-3")
        add_item(p, "OMI", "task", "C", parent="OMI-3")
        add_item(p, "OMI", "task", "Moved", parent="OMI-3")
        add_item(p, "OMI", "task", "X")
        ids = {key: repo.get_item(key)["id"] for key in
               ("OMI-1", "OMI-2", "OMI-3", "OMI-4", "OMI-5", "OMI-6", "OMI-7")}
        set_fields(p, "OMI-5", "main", status="cancelled", reason="no")
        conn.execute("INSERT INTO feedback_reports(project_id, number, key, kind, plugin, title, body,"
                     " former_item_id) VALUES (1, 1, 'FB-1', 'bug', '', 'Moved', 'body', ?)", (ids["OMI-6"],))
        repo.add_dependency(ids["OMI-1"], ids["OMI-2"], False)
        repo.add_dependency(ids["OMI-3"], ids["OMI-7"], False)
        repo.add_dependency(ids["OMI-4"], ids["OMI-3"], False)
        repo.add_dependency(ids["OMI-4"], ids["OMI-7"], False)
    keys = lambda item_ids: [repo.key_of(i) for i in item_ids]
    assert keys(repo.waiting_on(ids["OMI-1"])) == ["OMI-2"]
    assert keys(repo.waiting_on(ids["OMI-3"])) == ["OMI-7", "OMI-4"]
    assert keys(repo.waiting_on(ids["OMI-4"])) == ["OMI-3", "OMI-7"]
    assert keys(repo.waiting_on(ids["OMI-6"])) == ["OMI-7"]
    assert repo.waiting_on(ids["OMI-7"]) == []
