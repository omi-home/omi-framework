import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.move_items import move_items
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def _plan_task(board, key, number=1):
    conn, _ = board
    with transaction(conn):
        conn.execute("UPDATE items SET plan_path='docs/plans/p.md', plan_task_number=? WHERE key=?",
                     (number, key))


def _row(board, key):
    return board[1].items.item_dict(get_item(board[1], key))


def test_three_bugs_move_under_one_parent_and_both_parents_follow(board):
    old, new = _add(board, "feature", "Old"), _add(board, "feature", "New")
    bugs = [_add(board, "bug", f"B{i}", parent=old) for i in range(3)]
    conn, p = board
    with transaction(conn):
        set_fields(p, bugs[0], "main", status="done")
    assert (_row(board, old)["status"], _row(board, new)["status"]) == ("in_progress", "todo")

    with transaction(conn):
        changes, warnings = move_items(p, bugs, new, "main")
    assert changes == [{"key": key, "changed": ["parent"]} for key in bugs]
    assert warnings == []
    assert all(_row(board, key)["parent"] == new for key in bugs)
    assert (_row(board, old)["status"], _row(board, new)["status"]) == ("todo", "in_progress")
    for key in bugs:
        events = [(e["field"], e["old"], e["new"], e["actor"]) for e in history(p, key)]
        assert ("parent", old, new, "main") in events


def test_parent_none_detaches_every_key(board):
    parent = _add(board, "feature", "F")
    bugs = [_add(board, "bug", "B1", parent=parent), _add(board, "bug", "B2", parent=parent)]
    conn, p = board
    with transaction(conn):
        changes, warnings = move_items(p, bugs, None, "main")
    assert changes == [{"key": key, "changed": ["parent"]} for key in bugs]
    assert warnings == []
    assert all(_row(board, key)["parent"] is None for key in bugs)
    for key in bugs:
        events = [(e["field"], e["actor"]) for e in history(p, key)]
        assert ("parent", "main") in events


def test_plan_task_among_three_refuses_every_key(board):
    old, new = _add(board, "feature", "Old"), _add(board, "feature", "New")
    bugs = [_add(board, "bug", f"B{i}", parent=old) for i in range(3)]
    _plan_task(board, bugs[1])
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, bugs, new, "main")
    assert str(exc.value) == (f"{bugs[1]} is a task of docs/plans/p.md; import-plan would move it back")
    assert all(_row(board, key)["parent"] == old for key in bugs)
    assert all([e for e in history(p, key) if e["field"] == "parent"] == [] for key in bugs)


def test_every_bad_key_is_named_before_the_first_write(board):
    epic = _add(board, "epic", "E")
    good = _add(board, "feature", "Good")
    b, c = _add(board, "bug", "B"), _add(board, "bug", "C")
    _plan_task(board, b)
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [good, b, c, "OMI-99"], epic, "main")
    message = str(exc.value)
    assert "unknown item OMI-99" in message
    assert f"{b} is a task of docs/plans/p.md; import-plan would move it back" in message
    assert f"a bug cannot be in epic {epic}: an epic holds only feature, nfr, change" in message
    assert all(_row(board, key)["parent"] is None for key in (good, b, c))


def test_bug_under_epic_uses_check_parent_message(board):
    epic = _add(board, "epic", "E")
    bug = _add(board, "bug", "B")
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [bug], epic, "main")
    assert str(exc.value) == (f"a bug cannot be in epic {epic}: an epic holds only "
                              f"feature, nfr, change; put it under one of those")


def test_two_keys_under_a_cancelled_task_name_each_error_once(board):
    parent = _add(board, "task", "P")
    conn, p = board
    with transaction(conn):
        set_fields(p, parent, "main", status="cancelled", reason="dropped")
    a, b = _add(board, "task", "A"), _add(board, "task", "B")
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [a, b], parent, "main")
    assert str(exc.value) == (
        f"{parent} is cancelled\n{parent} is cancelled: it cannot be split; add an item beside it")


def test_cancelled_parent_is_refused(board):
    parent = _add(board, "feature", "F")
    conn, p = board
    with transaction(conn):
        set_fields(p, parent, "main", status="cancelled", reason="dropped")
    bug = _add(board, "bug", "B")
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [bug], parent, "main")
    assert str(exc.value) == f"{parent} is cancelled"
    assert _row(board, bug)["parent"] is None


@pytest.mark.parametrize("same", [True, False])
def test_parent_equal_or_below_item_is_refused(board, same):
    top = _add(board, "feature", "Top")
    below = _add(board, "feature", "Below", parent=top)
    conn, p = board
    target = top if same else below
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [top], target, "main")
    assert str(exc.value) == f"{top} cannot go under itself"
    assert _row(board, below)["parent"] == top


def test_parent_cycle_ends_and_move_succeeds(board):
    a = _add(board, "feature", "A")
    b = _add(board, "feature", "B")
    conn, p = board
    with transaction(conn):
        set_fields(p, b, "main", parent=a)
        set_fields(p, a, "main", parent=b)
    c = _add(board, "bug", "C")
    with transaction(conn):
        changes, warnings = move_items(p, [c], a, "main")
    assert changes == [{"key": c, "changed": ["parent"]}]
    assert warnings == []
    assert _row(board, c)["parent"] == a


def test_plan_feature_with_number_zero_moves_under_epic(board):
    epic = _add(board, "epic", "E")
    feature = _add(board, "feature", "F")
    _plan_task(board, feature, number=0)
    conn, p = board
    with transaction(conn):
        changes, warnings = move_items(p, [feature], epic, "main")
    assert changes == [{"key": feature, "changed": ["parent"]}]
    assert warnings == []
    assert _row(board, feature)["parent"] == epic


def test_repo_mismatch_under_a_group_is_refused(board):
    bug = _add(board, "bug", "B", repo="sandbox/api")
    good = _add(board, "task", "G", repo="sandbox/api")
    item = _add(board, "task", "T", repo="sandbox/other")
    conn, p = board
    with transaction(conn), pytest.raises(BoardError) as exc:
        move_items(p, [good, item], bug, "main")
    assert str(exc.value) == (
        f"{item} is in repo sandbox/other, {bug} in sandbox/api: "
        "a sub-task works in the repo of its group; give both the same --repo"
    )
    assert _row(board, good)["parent"] is None
    assert _row(board, item)["parent"] is None


def test_repo_mismatch_moves_with_warning(board):
    feature = _add(board, "feature", "F", repo="a")
    bug = _add(board, "bug", "B", repo="b")
    conn, p = board
    with transaction(conn):
        changes, warnings = move_items(p, [bug], feature, "main")
    assert changes == [{"key": bug, "changed": ["parent"]}]
    assert warnings == [f"{bug} is in b, {feature} in a: quality control and the release work per repo"]
    assert _row(board, bug)["parent"] == feature
