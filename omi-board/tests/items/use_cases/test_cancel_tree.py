import pytest
from helpers import make_root

from omi_board.entry import wiring
from omi_board.field_feedback.use_cases.adopt_item import adopt_item
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.cancel_tree import cancel_tree
from omi_board.items.use_cases.dependencies import add_dependency
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, wiring.items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def _row(board, key):
    return board[1].items.item_dict(get_item(board[1], key))


def _events(board, key):
    return [(e["field"], e["old"], e["new"], e["actor"]) for e in history(board[1], key)]


def _queue(board, key, state="queued"):
    conn, p = board
    with transaction(conn):
        conn.execute("INSERT INTO merge_queue(item_id, state) VALUES (?, ?)", (get_item(p, key)["id"], state))


def test_open_children_without_children_is_refused(board):
    parent = _add(board, "feature", "F")
    a, b = _add(board, "task", "A", parent=parent), _add(board, "task", "B", parent=parent)
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        cancel_tree(p, parent, "dropped", False, "main")
    assert str(exc.value) == f"{parent} has open children: {a}, {b}; add --children to cancel them too"
    assert all(_row(board, k)["status"] == "todo" for k in (parent, a, b))


def test_children_cancels_the_two_open_ones_and_parent_and_keeps_done(board):
    parent = _add(board, "feature", "F")
    done = _add(board, "task", "Done", parent=parent)
    a, b = _add(board, "task", "A", parent=parent), _add(board, "task", "B", parent=parent)
    conn, p = board
    with transaction(conn):
        set_fields(p, done, "main", status="done")
    with transaction(conn):
        keys = cancel_tree(p, parent, "dropped", True, "main")
    assert set(keys) == {parent, a, b}
    assert all(_row(board, k)["status"] == "cancelled" for k in keys)
    assert _row(board, done)["status"] == "done"
    for k in keys:
        assert ("cancelled", None, "dropped", "main") in _events(board, k)


def test_epic_with_features_and_tasks_cancels_all_levels(board):
    epic = _add(board, "epic", "E")
    fa = _add(board, "feature", "A", parent=epic)
    fb = _add(board, "feature", "B", parent=epic)
    a1, a2 = _add(board, "task", "A1", parent=fa), _add(board, "task", "A2", parent=fa)
    b1 = _add(board, "task", "B1", parent=fb)
    conn, p = board
    with transaction(conn):
        keys = cancel_tree(p, epic, "scope cut", True, "main")
    assert set(keys) == {epic, fa, fb, a1, a2, b1}
    assert all(_row(board, k)["status"] == "cancelled" for k in keys)


def test_active_stage_child_stops_the_whole_tree(board):
    parent = _add(board, "feature", "F")
    a = _add(board, "task", "A", parent=parent)
    b = _add(board, "task", "B", parent=parent)
    conn, p = board
    with transaction(conn):
        set_fields(p, b, "squad", stage="running")
    with transaction(conn), pytest.raises(BoardError) as exc:
        cancel_tree(p, parent, "dropped", True, "main")
    assert str(exc.value) == f"{b}: cannot cancel while the squad works on it (stage running); wait for it to stop"
    assert all(_row(board, k)["status"] != "cancelled" for k in (parent, a, b))


def test_merging_child_stops_the_whole_tree(board):
    parent = _add(board, "feature", "F")
    a = _add(board, "task", "A", parent=parent)
    b = _add(board, "task", "B", parent=parent)
    _queue(board, b, "merging")
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        cancel_tree(p, parent, "dropped", True, "main")
    assert str(exc.value) == f"{b}: cannot cancel while it is merging"
    assert all(_row(board, k)["status"] != "cancelled" for k in (parent, a, b))


def test_queued_child_is_cancelled_and_its_queue_row_is_gone(board):
    parent = _add(board, "feature", "F")
    a = _add(board, "task", "A", parent=parent)
    _queue(board, a)
    conn, p = board
    with transaction(conn):
        assert set(cancel_tree(p, parent, "dropped", True, "main")) == {parent, a}
    assert _row(board, a)["status"] == "cancelled"
    assert conn.execute("SELECT count(*) FROM merge_queue WHERE item_id=?", (get_item(p, a)["id"],)).fetchone()[0] == 0
    assert ("queue", "queued", None, "main") in _events(board, a)


def test_child_depends_on_another_child(board):
    parent = _add(board, "feature", "F")
    a = _add(board, "task", "A", parent=parent)
    b = _add(board, "task", "B", parent=parent)
    conn, p = board
    with transaction(conn):
        add_dependency(p, b, a, "main")
        keys = cancel_tree(p, parent, "dropped", True, "main")
    assert set(keys) == {parent, a, b}
    assert keys.index(b) < keys.index(a)
    assert all(_row(board, k)["status"] == "cancelled" for k in keys)


def test_epic_feature_b_depends_on_a_task_of_feature_a(board):
    epic = _add(board, "epic", "E")
    fa = _add(board, "feature", "A", parent=epic)
    fb = _add(board, "feature", "B", parent=epic)
    a1 = _add(board, "task", "A1", parent=fa)
    b1 = _add(board, "task", "B1", parent=fb)
    conn, p = board
    with transaction(conn):
        add_dependency(p, fb, a1, "main")
        keys = cancel_tree(p, epic, "dropped", True, "main")
    assert set(keys) == {epic, fa, fb, a1, b1}
    assert keys.index(fb) < keys.index(a1)
    assert all(_row(board, k)["status"] == "cancelled" for k in keys)


def test_done_named_parent_with_all_children_closed_cancels_only_parent(board):
    parent = _add(board, "feature", "F")
    done = _add(board, "task", "Done", parent=parent)
    cancelled = _add(board, "task", "Cancelled", parent=parent)
    conn, p = board
    with transaction(conn):
        set_fields(p, done, "main", status="done")
        set_fields(p, cancelled, "main", status="cancelled", reason="old")
    assert _row(board, parent)["status"] == "done"
    with transaction(conn):
        assert cancel_tree(p, parent, "dropped", False, "main") == [parent]
    assert _row(board, parent)["status"] == "cancelled"
    assert _row(board, done)["status"] == "done"
    assert _row(board, cancelled)["status"] == "cancelled"


def test_open_item_outside_depends_on_a_child_and_stops_the_whole_tree(board):
    parent = _add(board, "feature", "F")
    first = _add(board, "task", "First", parent=parent)
    child = _add(board, "task", "A", parent=parent)
    outside = _add(board, "task", "Outside")
    conn, p = board
    with transaction(conn):
        add_dependency(p, outside, child, "main")
    with transaction(conn), pytest.raises(BoardError) as exc:
        cancel_tree(p, parent, "dropped", True, "main")
    assert str(exc.value) == f"{child}: cannot cancel, {outside} depend on it; remove the dependency in the plan first"
    assert all(_row(board, k)["status"] != "cancelled" for k in (parent, first, child, outside))


def test_only_closed_children_work_without_children(board):
    parent = _add(board, "feature", "F")
    conn, p = board
    with transaction(conn):
        conn.execute("UPDATE items SET plan_path='docs/plans/f.md' WHERE key=?", (parent,))
    done = _add(board, "task", "Done", parent=parent)
    cancelled = _add(board, "task", "Cancelled", parent=parent)
    with transaction(conn):
        set_fields(p, done, "main", status="done")
        set_fields(p, cancelled, "main", status="cancelled", reason="old")
    assert _row(board, parent)["status"] == "in_review"
    with transaction(conn):
        assert cancel_tree(p, parent, "dropped", False, "main") == [parent]
    assert _row(board, parent)["status"] == "cancelled"
    assert (_row(board, done)["status"], _row(board, cancelled)["status"]) == ("done", "cancelled")


def test_only_open_child_moved_to_feedback_works_without_children(board):
    parent = _add(board, "feature", "F")
    child = _add(board, "task", "Moved", parent=parent)
    conn, p = board
    with transaction(conn):
        assert adopt_item(wiring.field_feedback_ports(conn), child) == "FB-1"
        assert cancel_tree(p, parent, "dropped", False, "main") == [parent]
    assert _row(board, parent)["status"] == "cancelled"
    assert _row(board, child)["status"] == "todo"


@pytest.mark.parametrize("children", [False, True])
def test_moved_item_can_be_cancelled_by_its_old_key(board, children):
    parent = _add(board, "feature", "F")
    moved = _add(board, "task", "Moved", parent=parent)
    conn, p = board
    with transaction(conn):
        assert adopt_item(wiring.field_feedback_ports(conn), moved) == "FB-1"
        assert cancel_tree(p, moved, "dropped", children, "main") == [moved]
    assert _row(board, moved)["status"] == "cancelled"
    assert ("cancelled", None, "dropped", "main") in _events(board, moved)
    assert _row(board, parent)["status"] == "done"
