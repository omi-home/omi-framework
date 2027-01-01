import pytest
from helpers import make_root

from omi_board.entry.wiring import findings_ports, items_ports, plans_ports
from omi_board.findings.use_cases.add_finding import add_finding
from omi_board.findings.use_cases.lifecycle import plan
from omi_board.findings.use_cases.list_findings import show as show_finding
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.delete_items import delete_items
from omi_board.items.use_cases.history import history
from omi_board.items.use_cases.set_fields import set_fields
from omi_board.items.use_cases.show_item import get_item
from omi_board.plans.adapters.sqlite_plans import SqlitePlans
from omi_board.plans.use_cases.import_plan import import_plan
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


@pytest.fixture
def board(tmp_path):
    conn = open_board(make_root(tmp_path))
    yield conn, items_ports(conn)
    conn.close()


def _add(board, kind, title, **kw):
    conn, p = board
    with transaction(conn):
        return add_item(p, "OMI", kind, title, **kw)


def _set(board, key, **f):
    conn, p = board
    with transaction(conn):
        set_fields(p, key, "main", **f)


def _status(board, key):
    return get_item(board[1], key)["status"]


def _feature(board, n=2):
    f = _add(board, "feature", "F")
    return f, [_add(board, "task", f"T{i}", parent=f) for i in range(n)]


def test_last_child_done_closes_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="done")
    assert _status(board, f) == "done"
    events = history(board[1], f)
    assert [(e["actor"], e["field"], e["old"], e["new"]) for e in events if e["actor"] == "board"] == [
        ("board", "status", "todo", "in_progress"), ("board", "status", "in_progress", "done")]


def test_one_open_child_keeps_feature_open(board):
    f, (a, _) = _feature(board)
    _set(board, a, status="done")
    assert _status(board, f) == "in_progress"


def test_cancelled_child_counts_as_closed(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="cancelled", reason="no")
    assert _status(board, f) == "done"


def test_new_child_reopens_done_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, status="done")
    _add(board, "task", "T3", parent=f)
    assert _status(board, f) == "in_progress"


def test_cancelled_feature_untouched(board):
    f, (a,) = _feature(board, 1)
    _set(board, f, status="cancelled", reason="no")
    _set(board, a, status="done")
    assert _status(board, f) == "cancelled"


def test_feature_left_without_children_untouched(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, parent=None)
    assert _status(board, f) == "todo"


def test_task_moved_under_done_feature_reopens_it(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, status="done")
    assert _status(board, f) == "done"
    other = _add(board, "task", "Loose")
    _set(board, other, parent=f)
    assert _status(board, f) == "in_progress"


def test_last_open_child_moved_out_closes_old_feature(board):
    f, (a, b) = _feature(board)
    _set(board, a, status="done")
    _set(board, b, parent=None)
    assert _status(board, f) == "done"


def test_done_child_back_to_todo_reopens_feature(board):
    f, (a,) = _feature(board, 1)
    _set(board, a, status="done")
    assert _status(board, f) == "done"
    _set(board, a, status="in_progress")
    assert _status(board, f) == "in_progress"


def _plan(board, key):
    conn, _ = board
    with transaction(conn):
        conn.execute("UPDATE items SET plan_path='docs/plans/p.md' WHERE key=?", (key,))


def test_last_child_of_a_planned_feature_puts_it_in_review(board):
    f, (a, b) = _feature(board)
    _plan(board, f)
    _set(board, a, status="done")
    _set(board, b, status="done")
    assert _status(board, f) == "in_review"
    assert any(e["actor"] == "board" for e in history(board[1], f))


def test_bug_added_to_a_planned_feature_reopens_it(board):
    f, (a, b) = _feature(board)
    _plan(board, f)
    _set(board, a, status="done")
    _set(board, b, status="done")
    conn, _ = board
    with transaction(conn):
        conn.execute("UPDATE items SET plan_review='clean', plan_review_findings=0 WHERE key=?", (f,))
    _add(board, "bug", "B", parent=f)
    row = get_item(board[1], f)
    assert (row["status"], row["plan_review"], row["plan_review_findings"]) == ("in_progress", None, None)


def test_feature_going_to_in_progress_moves_its_epic(board):
    epic = _add(board, "epic", "E")
    f = _add(board, "feature", "F", parent=epic)
    _add(board, "task", "T", parent=f)
    _set(board, f, status="in_progress")
    assert _status(board, epic) == "in_progress"


def test_task_of_a_change_under_a_feature_in_an_epic_starts_all_ancestors(board):
    epic = _add(board, "epic", "E")
    f = _add(board, "feature", "F", parent=epic)
    cr = _add(board, "change", "C", parent=f)
    t = _add(board, "task", "T", parent=cr)
    _set(board, t, status="in_progress")
    assert (_status(board, cr), _status(board, f), _status(board, epic)) == (
        "in_progress", "in_progress", "in_progress")


def test_a_blocked_task_without_work_follows_its_sub_task(board):
    t = _add(board, "task", "T")
    _set(board, t, status="blocked")
    _add(board, "task", "S", parent=t)
    assert (_status(board, t), get_item(board[1], t)["stage"]) == ("todo", None)


def test_a_bug_is_done_with_its_last_sub_task(board):
    f = _add(board, "feature", "F")
    bug = _add(board, "bug", "B", parent=f)
    a = _add(board, "task", "A", parent=bug)
    b = _add(board, "task", "C", parent=bug)
    _set(board, a, status="done")
    assert (_status(board, bug), _status(board, f)) == ("in_progress", "in_progress")
    _set(board, b, status="done")
    assert (_status(board, bug), _status(board, f)) == ("done", "done")


def test_a_half_done_group_keeps_its_status_and_stage(board):
    f = _add(board, "feature", "F")
    g = _add(board, "task", "G", parent=f)
    _set(board, g, stage="waiting")
    a = _add(board, "task", "A", parent=g)
    assert (_status(board, g), get_item(board[1], g)["stage"]) == ("todo", "waiting")
    _set(board, a, status="done")
    assert (_status(board, g), get_item(board[1], g)["stage"]) == ("todo", "waiting")
    assert _status(board, f) == "todo"


def test_a_ready_item_loses_its_stage_when_it_becomes_a_group(board):
    g = _add(board, "task", "G")
    _set(board, g, stage="ready")
    assert get_item(board[1], g)["stage"] == "ready"
    _add(board, "task", "A", parent=g)
    assert get_item(board[1], g)["stage"] is None
    assert [(e["actor"], e["field"], e["old"], e["new"]) for e in history(board[1], g)
            if e["actor"] == "board"] == [("board", "stage", "ready", None)]


@pytest.mark.parametrize("how", ["delete", "move"])
@pytest.mark.parametrize("via", ["stage", "status"])
def test_a_done_task_that_is_no_group_anymore_keeps_its_status_and_stage(board, how, via):
    f = _add(board, "feature", "F")
    g = _add(board, "task", "G", parent=f)
    a = _add(board, "task", "A", parent=g)
    b = _add(board, "task", "B", parent=g)
    _set(board, a, status="cancelled", reason="no")
    _set(board, b, status="cancelled", reason="no")
    if via == "stage":
        _set(board, g, stage="done")
    else:
        _set(board, g, status="done")
    assert (_status(board, g), get_item(board[1], g)["stage"], _status(board, f)) == ("done", "done", "done")
    if how == "delete":
        assert delete_items(board[1], [a], False, "dropped", "main") == [a]
    else:
        _set(board, a, parent=None)
    assert (_status(board, g), get_item(board[1], g)["stage"], _status(board, f)) == ("done", "done", "done")


def test_a_group_gives_its_findings_back(board, subtests, tmp_path):
    conn, p = board
    fp = findings_ports(conn)

    def _plan_for(group):
        with transaction(conn):
            key = add_finding(fp, item=group, repo=None, file="a.py", line_start=1,
                              line_end=None, severity="nit", text="nit in a.py", actor="main")
            plan(fp, [key], group, "main")
        return key

    def _check_open(key):
        found = show_finding(fp, key)
        assert (found["status"], found["fixed_by"]) == ("open", None)

    with subtests.test("a sub-task is added"):
        group = _add(board, "task", "G")
        key = _plan_for(group)
        _add(board, "task", "S", parent=group)
        _check_open(key)

    with subtests.test("a sub-task is moved under it"):
        group = _add(board, "task", "G")
        key = _plan_for(group)
        loose = _add(board, "task", "S")
        _set(board, loose, parent=group)
        _check_open(key)

    with subtests.test("a sub-task is imported"):
        group = _add(board, "task", "G")
        key = _plan_for(group)
        plan_rel = "docs/plans/p.md"
        path = tmp_path / plan_rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# P\n\n### Task 5: Group\n\n### Task 5.1: Sub\n\n**Files:**\n- Create: `a.py`\n",
                        encoding="utf-8")
        with transaction(conn):
            SqlitePlans(conn).mark_plan_task(p.items.get_item(group)["id"], plan_rel, 5)
            import_plan(plans_ports(conn, tmp_path), path, repo="sandbox/api", actor="main")
        _check_open(key)

    with subtests.test("a cancelled sub-task is opened again"):
        group = _add(board, "task", "G")
        sub = _add(board, "task", "S", parent=group)
        _set(board, sub, status="cancelled", reason="no")
        key = _plan_for(group)
        _set(board, sub, status="todo")
        _check_open(key)

    with subtests.test("a half done group keeps its findings"):
        group = _add(board, "task", "G")
        _set(board, group, stage="waiting")
        key = _plan_for(group)
        _add(board, "task", "S", parent=group)
        found = show_finding(fp, key)
        assert (found["status"], found["fixed_by"]) == ("planned", group)


def test_a_ready_parent_with_all_cancelled_sub_tasks_keeps_its_stage(board):
    g = _add(board, "task", "G")
    a = _add(board, "task", "A", parent=g)
    b = _add(board, "task", "B", parent=g)
    _set(board, a, status="cancelled", reason="no")
    _set(board, b, status="cancelled", reason="no")
    _set(board, g, stage="ready")
    assert get_item(board[1], g)["stage"] == "ready"
    assert delete_items(board[1], [a], False, "dropped", "main") == [a]
    assert (get_item(board[1], g)["status"], get_item(board[1], g)["stage"]) == ("todo", "ready")


def test_a_reopened_bug_at_stage_done_follows_its_sub_tasks_after_a_split(board):
    f = _add(board, "feature", "F")
    bug = _add(board, "bug", "B", parent=f)
    _set(board, bug, stage="done")
    _set(board, bug, status="todo")
    assert (_status(board, bug), get_item(board[1], bug)["stage"]) == ("todo", "done")
    a = _add(board, "task", "A", parent=bug)
    b = _add(board, "task", "C", parent=bug)
    assert get_item(board[1], bug)["stage"] is None
    assert [(e["old"], e["new"]) for e in history(board[1], bug)
            if (e["actor"], e["field"]) == ("board", "stage")] == [("done", None)]
    _set(board, a, status="in_progress")
    assert (_status(board, bug), _status(board, f)) == ("in_progress", "in_progress")
    _set(board, a, status="done")
    _set(board, b, status="done")
    assert (_status(board, bug), _status(board, f)) == ("done", "done")


def test_a_finished_task_is_open_again_with_its_reopened_sub_task(board):
    f = _add(board, "feature", "F")
    g = _add(board, "task", "G", parent=f)
    a = _add(board, "task", "A", parent=g)
    _set(board, a, status="cancelled", reason="no")
    _set(board, g, stage="done")
    assert (_status(board, g), _status(board, f)) == ("done", "done")
    _set(board, a, status="todo")
    assert (_status(board, g), get_item(board[1], g)["stage"], _status(board, f)) == ("todo", None, "todo")


def test_task_start_under_two_features_parented_to_each_other(board):
    a = _add(board, "feature", "A")
    b = _add(board, "feature", "B")
    _set(board, a, parent=b)
    _set(board, b, parent=a)
    t = _add(board, "task", "T", parent=a)
    _set(board, t, status="in_progress")
    assert (_status(board, a), _status(board, b)) == ("in_progress", "in_progress")
