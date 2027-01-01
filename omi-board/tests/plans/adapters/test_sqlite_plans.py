"""plans.adapters.sqlite_plans: the plan columns, plan links and plan-task dependencies of board items."""
import sqlite3

import pytest
from helpers import make_root

from omi_board.entry.wiring import items_ports
from omi_board.items.use_cases.add_item import add_item
from omi_board.items.use_cases.dependencies import add_dependency
from omi_board.items.use_cases.links import add_link
from omi_board.plans.adapters.sqlite_plans import SqlitePlans
from omi_board.shared.adapters.sqlite.connection import open_board


@pytest.fixture
def conn(tmp_path):
    board = open_board(make_root(tmp_path))
    yield board
    board.close()


def _item(conn, title, plan_rel=None, number=None):
    key = add_item(items_ports(conn), "OMI", "task", title, repo="r")
    item_id = items_ports(conn).items.get_item(key)["id"]
    if plan_rel is not None:
        SqlitePlans(conn).mark_plan_task(item_id, plan_rel, number)
    return key, item_id


def test_mark_plan_task_and_task_item(conn):
    key, _ = _item(conn, "A", "docs/plans/p.md", 1)
    row = SqlitePlans(conn).task_item("docs/plans/p.md", 1)
    assert (row["key"], row["kind"], row["repo"]) == (key, "task", "r")
    assert SqlitePlans(conn).task_item("docs/plans/p.md", 2) is None


def test_set_kind(conn):
    key, item_id = _item(conn, "A")
    SqlitePlans(conn).set_kind(item_id, "change")
    assert items_ports(conn).items.get_item(key)["kind"] == "change"


def test_plan_links_are_only_plan_spec_and_design(conn):
    key, item_id = _item(conn, "A")
    for kind, target in (("plan", "p.md"), ("design", "d/x.html"), ("pr", "http://x")):
        add_link(items_ports(conn), key, kind, target, "main")
    assert SqlitePlans(conn).plan_links(item_id) == {("plan", "p.md"), ("design", "d/x.html")}


def test_plan_tasks_skip_the_feature_and_other_plans(conn):
    _item(conn, "F", "docs/plans/p.md", 0)
    a, _ = _item(conn, "A", "docs/plans/p.md", 1)
    _item(conn, "B", "docs/plans/q.md", 1)
    rows = SqlitePlans(conn).plan_tasks("docs/plans/p.md")
    assert [(r["plan_task_number"], r["key"], r["title"], r["status"]) for r in rows] == [(1, a, "A", "todo")]


def test_has_items_false_on_empty_board_and_true_after_item(conn):
    # Catches: import-plan backing up an empty board (SELECT 1 has_items) before any item exists.
    assert SqlitePlans(conn).has_items() is False
    _item(conn, "A")
    assert SqlitePlans(conn).has_items() is True


def test_closed_tasks_reports_done_and_cancelled_of_one_plan(conn):
    # Catches: PlansRepo.closed_tasks missing from the port, or a plan's status leaking into another.
    _item(conn, "A", "docs/plans/p.md", 1)
    _item(conn, "B", "docs/plans/p.md", 2)
    _item(conn, "C", "docs/plans/q.md", 3)
    conn.execute("UPDATE items SET status='done' WHERE plan_task_number=1")
    conn.execute("UPDATE items SET status='cancelled' WHERE plan_task_number=2")
    conn.execute("UPDATE items SET status='done' WHERE plan_task_number=3")
    conn.commit()
    assert SqlitePlans(conn).closed_tasks("docs/plans/p.md") == {1: "done", 2: "cancelled"}
    assert SqlitePlans(conn).closed_tasks("docs/plans/q.md") == {3: "done"}


def test_dependencies_among(conn):
    a, a_id = _item(conn, "A")
    b, b_id = _item(conn, "B")
    c, c_id = _item(conn, "C")
    add_dependency(items_ports(conn), b, a, "main")
    add_dependency(items_ports(conn), c, a, "main")
    assert SqlitePlans(conn).dependencies_among([a_id, b_id]) == [(b_id, a_id)]


def test_5_1_and_5_10_are_two_tasks(conn):
    plans = SqlitePlans(conn)
    five, five_id = _item(conn, "Five", "docs/plans/p.md", 5)
    one, one_id = _item(conn, "One", "docs/plans/p.md", "5.1")
    ten, ten_id = _item(conn, "Ten", "docs/plans/p.md", "5.10")
    assert plans.task_item("docs/plans/p.md", 5)["key"] == five
    assert plans.task_item("docs/plans/p.md", "5.1")["key"] == one
    assert plans.task_item("docs/plans/p.md", "5.10")["key"] == ten
    assert [(r["plan_task_number"], r["id"], r["key"], r["title"], r["status"])
            for r in plans.plan_tasks("docs/plans/p.md")] == [
        (5, five_id, five, "Five", "todo"),
        ("5.1", one_id, one, "One", "todo"),
        ("5.10", ten_id, ten, "Ten", "todo"),
    ]
    conn.execute("UPDATE items SET status='done' WHERE id=?", (ten_id,))
    assert plans.closed_tasks("docs/plans/p.md") == {"5.10": "done"}


def test_a_plan_cannot_hold_a_number_twice(conn):
    plans = SqlitePlans(conn)
    _, five_id = _item(conn, "Five", "docs/plans/p.md", 5)
    _, one_id = _item(conn, "One", "docs/plans/p.md", "5.1")
    dup_five, dup_five_id = _item(conn, "Another Five")
    dup_one, dup_one_id = _item(conn, "Another One")
    with pytest.raises(sqlite3.IntegrityError):
        plans.mark_plan_task(dup_five_id, "docs/plans/p.md", 5)
    with pytest.raises(sqlite3.IntegrityError):
        plans.mark_plan_task(dup_one_id, "docs/plans/p.md", "5.1")
    assert plans.task_item("docs/plans/p.md", 5)["key"] != dup_five
    assert plans.task_item("docs/plans/p.md", "5.1")["key"] != dup_one
