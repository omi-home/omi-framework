import pytest

from omi_board.items.domain.parent_status import parent_status


@pytest.mark.parametrize("children", [[], ["todo"], ["done", "todo"]])
def test_cancelled_stays_cancelled(children):
    assert parent_status("feature", "cancelled", children, True) == "cancelled"


def test_todo_without_children_stays_todo():
    assert parent_status("feature", "todo", [], True) == "todo"


def test_todo_with_only_todo_children_stays_todo():
    assert parent_status("feature", "todo", ["todo", "todo"], False) == "todo"


@pytest.mark.parametrize("child", ["in_progress", "in_review", "blocked", "done"])
def test_todo_with_a_started_child_is_in_progress(child):
    assert parent_status("feature", "todo", ["todo", child], False) == "in_progress"


def test_epic_todo_with_in_qc_child_is_in_progress():
    assert parent_status("epic", "todo", ["in_qc"], False) == "in_progress"


def test_planned_parent_with_done_and_cancelled_children_is_in_review():
    assert parent_status("feature", "in_progress", ["done", "cancelled"], True) == "in_review"


def test_parent_without_plan_and_all_closed_children_is_done():
    assert parent_status("feature", "in_progress", ["done", "done"], False) == "done"


def test_all_cancelled_children_close_a_planned_parent():
    assert parent_status("feature", "in_progress", ["cancelled", "cancelled"], True) == "done"


@pytest.mark.parametrize("current", ["in_review", "in_qc", "done"])
def test_planned_parent_with_done_child_keeps_its_quality_status(current):
    assert parent_status("feature", current, ["done"], True) == current


def test_done_parent_with_a_todo_child_goes_back_to_in_progress():
    assert parent_status("feature", "done", ["done", "todo"], True) == "in_progress"


def test_epic_with_all_done_children_is_done():
    assert parent_status("epic", "in_progress", ["done", "done"], False) == "done"
