"""items/use_cases/delete_items.py: the rules that gate a delete, and the record it keeps."""
import dataclasses
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from helpers import make_root

from omi_board.entry import wiring
from omi_board.field_feedback.use_cases.adopt_item import adopt_item
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.delete_items import check_delete, delete_items
from omi_board.items.use_cases.dependencies import add_dependency
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.shared.adapters.sqlite.connection import board_file, open_board, transaction
from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.stamps import stamp


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, wiring.items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def _cancel(board, key, reason="dropped"):
    conn, p = board
    with transaction(conn):
        set_fields(p, key, "main", status="cancelled", reason=reason)


def _delete(board, keys, children=False, reason="dropped", actor="main"):
    conn, p = board
    return delete_items(p, keys, children, reason, actor)


def test_a_todo_or_done_item_is_refused(board):
    todo = _add(board, "task", "T")
    done = _add(board, "task", "D")
    conn, p = board
    with transaction(conn):
        set_fields(p, done, "main", status="done")
    for key, status in ((todo, "todo"), (done, "done")):
        with pytest.raises(BoardError) as exc:
            _delete(board, [key])
        assert str(exc.value) == f"{key} is {status}: only cancelled items are deleted"
    assert get_item(p, todo)["status"] == "todo"
    assert get_item(p, done)["status"] == "done"
    assert p.deleted.list() == []


def test_children_without_children_is_refused(board):
    parent = _add(board, "feature", "F")
    a = _add(board, "task", "A", parent=parent)
    b = _add(board, "task", "B", parent=parent)
    for key in (parent, a, b):
        _cancel(board, key)
    with pytest.raises(BoardError) as exc:
        _delete(board, [parent])
    assert str(exc.value) == f"{parent} has children: {a}, {b}; add --children to delete them too"
    assert get_item(board[1], parent)["status"] == "cancelled"


def test_children_with_one_done_is_refused(board):
    parent = _add(board, "feature", "F")
    done = _add(board, "task", "Done", parent=parent)
    gone = _add(board, "task", "Gone", parent=parent)
    conn, p = board
    with transaction(conn):
        set_fields(p, done, "main", status="done")
    _cancel(board, gone)
    _cancel(board, parent)
    with pytest.raises(BoardError) as exc:
        _delete(board, [parent], children=True)
    assert str(exc.value) == f"{done} is done: only cancelled items are deleted"
    assert get_item(p, parent)["status"] == "cancelled"
    assert get_item(p, done)["status"] == "done"


def test_an_open_item_outside_depends_on_it(board):
    target = _add(board, "task", "T")
    outside = _add(board, "task", "O")
    conn, p = board
    _cancel(board, target)
    with transaction(conn):
        add_dependency(p, outside, target, "main")
    with pytest.raises(BoardError) as exc:
        _delete(board, [target])
    assert str(exc.value) == f"{target}: cannot delete, {outside} depend on it"
    assert get_item(p, target)["status"] == "cancelled"


def test_a_done_item_outside_depends_on_it(board):
    target = _add(board, "task", "T")
    outside = _add(board, "task", "O")
    conn, p = board
    _cancel(board, target)
    with transaction(conn):
        add_dependency(p, outside, target, "main")
        set_fields(p, outside, "main", status="done")
    with pytest.raises(BoardError) as exc:
        _delete(board, [target])
    assert str(exc.value) == f"{target}: cannot delete, {outside} depend on it"
    assert get_item(p, target)["status"] == "cancelled"


def test_the_only_dependent_moved_to_feedback_loses_its_dependency_row(board):
    target = _add(board, "task", "T")
    dependent = _add(board, "task", "D")
    conn, p = board
    with transaction(conn):
        add_dependency(p, dependent, target, "main")
        assert adopt_item(wiring.field_feedback_ports(conn), dependent) == "FB-1"
    _cancel(board, target)
    assert _delete(board, [target]) == [target]
    with pytest.raises(BoardError):
        get_item(p, target)
    moved = get_item(p, dependent)
    assert (moved["key"], moved["status"]) == (dependent, "todo")
    dep_id = moved["id"]
    assert conn.execute("SELECT count(*) FROM item_dependencies WHERE item_id=?", (dep_id,)).fetchone()[0] == 0


def test_a_file_lock_refuses_the_delete(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    with transaction(conn):
        conn.execute("INSERT INTO file_locks(item_id, repo_path, path) VALUES (?, '', 'a.py')",
                     (get_item(p, target)["id"],))
    with pytest.raises(BoardError) as exc:
        _delete(board, [target])
    assert str(exc.value) == f"{target}: cannot delete while it holds a file lock"
    assert get_item(p, target)["status"] == "cancelled"


def test_a_merge_queue_row_refuses_the_delete(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    with transaction(conn):
        conn.execute("INSERT INTO merge_queue(item_id) VALUES (?)", (get_item(p, target)["id"],))
    with pytest.raises(BoardError) as exc:
        _delete(board, [target])
    assert str(exc.value) == f"{target}: cannot delete while it is in the merge queue"
    assert get_item(p, target)["status"] == "cancelled"


def test_a_live_sign_younger_than_90_seconds_refuses_the_delete(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    now = datetime.now(timezone.utc)
    tid = get_item(p, target)["id"]
    with transaction(conn):
        conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'working', ?)",
                     (tid, stamp(now)))
    with pytest.raises(BoardError) as exc:
        _delete(board, [target])
    assert str(exc.value) == f"{target}: cannot delete while a squad command is live on it"
    with transaction(conn):   # a sign older than 90 s is a dead command: the delete goes ahead
        conn.execute("UPDATE live_signs SET signed_at=? WHERE item_id=?",
                     (stamp(now - timedelta(seconds=300)), tid))
    assert _delete(board, [target]) == [target]


def test_a_key_moved_to_feedback_is_refused(board):
    moved = _add(board, "task", "M")
    conn, p = board
    with transaction(conn):
        assert adopt_item(wiring.field_feedback_ports(conn), moved) == "FB-1"
    with pytest.raises(BoardError) as exc:
        _delete(board, [moved])
    assert str(exc.value) == f"{moved} is now FB-1"
    assert get_item(p, moved)["key"] == moved


def test_two_keys_one_bad_deletes_nothing(board):
    good = _add(board, "task", "Good")
    bad = _add(board, "task", "Bad")
    _cancel(board, good)
    with pytest.raises(BoardError) as exc:
        _delete(board, [good, bad])
    assert str(exc.value) == f"{bad} is todo: only cancelled items are deleted"
    assert get_item(board[1], good)["status"] == "cancelled"
    assert board[1].deleted.list() == []


def test_a_cancelled_tree_goes_with_the_record(board):
    feature = _add(board, "feature", "F")
    first = _add(board, "task", "First", parent=feature)
    second = _add(board, "task", "Second", parent=feature)
    for key in (feature, first, second):
        _cancel(board, key)
    conn, p = board
    with transaction(conn):
        conn.execute("INSERT INTO agent_runs(item_id, slot, input_tokens, output_tokens, cost_usd)"
                     " VALUES (?, 'eng-1', 100, 40, 0.5)", (get_item(p, first)["id"],))
    assert _delete(board, [feature], children=True) == [first, second, feature]
    records = {r["key"]: r for r in p.deleted.list()}
    assert set(records) == {feature, first, second}
    row = records[first]
    assert (row["kind"], row["title"], row["parent_key"], row["reason"], row["actor"]) == \
           ("task", "First", feature, "dropped", "main")
    assert (row["runs"], row["input_tokens"], row["output_tokens"], row["cost_usd"]) == (1, 100, 40, 0.5)
    other = records[second]
    assert (other["runs"], other["input_tokens"], other["cost_usd"]) == (0, 0, 0)
    assert (other["kind"], other["parent_key"]) == ("task", feature)
    assert records[feature]["parent_key"] is None
    for key in (feature, first, second):
        with pytest.raises(BoardError):
            get_item(p, key)


def test_after_a_delete_no_row_of_the_item_is_left(board):
    target = _add(board, "task", "T")
    other = _add(board, "task", "O")
    _cancel(board, target)
    conn, p = board
    tid = get_item(p, target)["id"]
    with transaction(conn):
        p.items.add_label(tid, "ui", False)
        p.items.add_link(tid, "spec", "docs/x.md", False)
        p.items.add_files(tid, ["a.py"], "scope")
        p.items.add_dependency(tid, get_item(p, other)["id"], False)
        conn.execute("INSERT INTO agent_runs(item_id, slot) VALUES (?, 'eng-1')", (tid,))
        conn.execute("INSERT INTO live_signs(item_id, state, signed_at) VALUES (?, 'working', ?)",
                     (tid, stamp(datetime.now(timezone.utc) - timedelta(seconds=300))))
    assert _delete(board, [target]) == [target]
    for table in ("item_labels", "item_files", "item_links", "file_locks", "merge_queue", "agent_runs",
                  "item_events", "live_signs", "feedback_fixes"):
        assert conn.execute(f"SELECT count(*) FROM {table} WHERE item_id=?", (tid,)).fetchone()[0] == 0, table
    assert conn.execute("SELECT count(*) FROM item_dependencies WHERE item_id=? OR depends_on_item_id=?",
                        (tid, tid)).fetchone()[0] == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_finding_found_in_it_stays_unlinked(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    tid = get_item(p, target)["id"]
    with transaction(conn):
        conn.execute("INSERT INTO findings(number, key, found_in_item_id, repo_path, file_path, line_start,"
                     " severity, text) VALUES (1, 'F-1', ?, 'r', 'a.py', 1, 'nit', 'one')", (tid,))
    assert _delete(board, [target]) == [target]
    row = conn.execute("SELECT found_in_item_id, status FROM findings WHERE key='F-1'").fetchone()
    assert (row["found_in_item_id"], row["status"]) == (None, "open")


def test_a_planned_finding_it_was_to_fix_opens(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    tid = get_item(p, target)["id"]
    with transaction(conn):
        conn.execute("INSERT INTO findings(number, key, repo_path, file_path, line_start, severity, text,"
                     " status, fixed_by_item_id) VALUES (1, 'F-1', 'r', 'a.py', 1, 'bug', 'two', 'planned', ?)",
                     (tid,))
    assert _delete(board, [target]) == [target]
    row = conn.execute("SELECT status, fixed_by_item_id FROM findings WHERE key='F-1'").fetchone()
    assert (row["status"], row["fixed_by_item_id"]) == ("open", None)


def test_a_feedback_report_it_was_to_fix_keeps_the_report(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    with transaction(conn):
        from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
        reports = SqliteReports(conn)
        report = reports.add("bug", "omi-squad", "gate ignores verify paths", "body", False)
        reports.add_fix(report, target, "plan")
    assert _delete(board, [target]) == [target]
    assert conn.execute("SELECT count(*) FROM feedback_reports WHERE key=?", (report,)).fetchone()[0] == 1
    rid = conn.execute("SELECT id FROM feedback_reports WHERE key=?", (report,)).fetchone()[0]
    assert conn.execute("SELECT count(*) FROM feedback_fixes WHERE report_id=?", (rid,)).fetchone()[0] == 0


@pytest.mark.parametrize("children", [False, True])
def test_a_child_moved_to_feedback_is_never_part_of_the_tree(board, children):
    feature = _add(board, "feature", "F")
    child = _add(board, "task", "C", parent=feature)
    conn, p = board
    with transaction(conn):
        assert adopt_item(wiring.field_feedback_ports(conn), child) == "FB-1"
    _cancel(board, feature)
    assert _delete(board, [feature], children=children) == [feature]
    with pytest.raises(BoardError):
        get_item(p, feature)
    moved = get_item(p, child)
    assert (moved["key"], moved["parent_item_id"]) == (child, None)


def test_the_reason_cannot_be_empty(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    with pytest.raises(BoardError) as exc:
        _delete(board, [target], reason="  ")
    assert str(exc.value) == "delete needs a reason (--reason <text>)"
    assert get_item(board[1], target)["status"] == "cancelled"


def test_check_delete_returns_the_items_deepest_first(board):
    feature = _add(board, "feature", "F")
    first = _add(board, "task", "First", parent=feature)
    deeper = _add(board, "task", "Deeper", parent=first)
    for key in (feature, first, deeper):
        _cancel(board, key)
    rows = check_delete(board[1], [feature], True)
    assert [r["key"] for r in rows] == [deeper, first, feature]
    assert [r["id"] for r in rows] == [get_item(board[1], k)["id"] for k in (deeper, first, feature)]


class _WritesBeforeTheLock:
    """The items repo with one change a second connection writes just before the write lock is taken."""

    def __init__(self, inner, other, item_id):
        self.inner, self.other, self.item_id = inner, other, item_id

    def transaction(self):
        self.other.execute("UPDATE items SET status='todo' WHERE id=?", (self.item_id,))
        return self.inner.transaction()

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_a_change_just_before_the_transaction_refuses_the_delete(board):
    target = _add(board, "task", "T")
    _cancel(board, target)
    conn, p = board
    tid = get_item(p, target)["id"]
    other = sqlite3.connect(board_file(conn), isolation_level=None)
    try:
        sneaky = dataclasses.replace(p, items=_WritesBeforeTheLock(p.items, other, tid))
        with pytest.raises(BoardError) as exc:
            delete_items(sneaky, [target], False, "dropped", "main")
    finally:
        other.close()
    assert str(exc.value) == f"{target} is todo: only cancelled items are deleted"
    assert get_item(p, target)["status"] == "todo"
    assert p.deleted.list() == []


def test_items_that_are_each_others_parent_keep_their_parent_keys(board):
    first = _add(board, "feature", "A")
    second = _add(board, "feature", "B", parent=first)
    conn, p = board
    with transaction(conn):   # a circle of parents, as edit --parent accepts one today
        set_fields(p, first, "main", parent=second)
    for key in (first, second):
        _cancel(board, key)
    assert _delete(board, [first], children=True) == [first, second]
    records = {r["key"]: r for r in p.deleted.list()}
    assert records[first]["parent_key"] == second
    assert records[second]["parent_key"] == first
    for key in (first, second):
        with pytest.raises(BoardError):
            get_item(p, key)


def test_an_unknown_and_a_todo_key_name_both_and_delete_nothing(board):
    todo = _add(board, "task", "T")
    conn, p = board
    with pytest.raises(BoardError) as exc:
        _delete(board, ["OMI-9", todo])
    assert str(exc.value) == f"unknown item OMI-9\n{todo} is todo: only cancelled items are deleted"
    assert get_item(p, todo)["status"] == "todo"
    assert p.deleted.list() == []
