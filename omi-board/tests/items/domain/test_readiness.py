from omi_board.items.domain.readiness import waits_for


def row(key, number, kind="task", status="todo", parent=None, depends_on=(), stage=None):
    return {"key": key, "number": number, "kind": kind, "status": status, "stage": stage,
            "parent": parent, "depends_on": list(depends_on)}


def test_todo_without_dependencies_waits_for_nothing():
    assert waits_for([row("OMI-1", 1)]) == {"OMI-1": []}


def test_todo_waits_for_dependencies_that_are_not_done():
    items = [
        row("OMI-1", 1, status="done"),
        row("OMI-2", 2, status="in_review"),
        row("OMI-3", 3, status="cancelled"),
        row("OMI-4", 4, depends_on=["OMI-1", "OMI-2", "OMI-3"]),
    ]
    assert waits_for(items)["OMI-4"] == ["OMI-2", "OMI-3"]


def test_waits_for_keys_are_ordered_by_number():
    items = [
        row("OMI-2", 2, status="in_review"),
        row("OMI-10", 10, status="in_review"),
        row("OMI-1", 1, depends_on=["OMI-10", "OMI-2"]),
    ]
    assert waits_for(items)["OMI-1"] == ["OMI-2", "OMI-10"]


def test_started_item_with_open_dependency_waits_for_nothing():
    items = [row("OMI-1", 1), row("OMI-2", 2, status="in_progress", depends_on=["OMI-1"])]
    assert waits_for(items)["OMI-2"] == []


def test_todo_parent_waits_for_the_union_of_all_open_children():
    items = [
        row("OMI-1", 1, "feature"),
        row("OMI-2", 2, status="done"),
        row("OMI-3", 3, status="in_review"),
        row("OMI-4", 4, status="cancelled"),
        row("OMI-5", 5, parent="OMI-1", depends_on=["OMI-4"]),
        row("OMI-6", 6, parent="OMI-1", depends_on=["OMI-3", "OMI-4"]),
        row("OMI-7", 7, status="done", parent="OMI-1", depends_on=["OMI-3"]),
        row("OMI-8", 8, status="cancelled", parent="OMI-1"),
    ]
    assert waits_for(items)["OMI-1"] == ["OMI-3", "OMI-4"]


def test_todo_parent_with_one_ready_open_child_waits_for_nothing():
    items = [
        row("OMI-1", 1, "feature"),
        row("OMI-2", 2, status="in_review"),
        row("OMI-3", 3, parent="OMI-1", depends_on=["OMI-2"]),
        row("OMI-4", 4, parent="OMI-1"),
    ]
    assert waits_for(items)["OMI-1"] == []


def test_epic_waits_for_its_feature():
    items = [
        row("OMI-1", 1, "epic"),
        row("OMI-2", 2, "feature", parent="OMI-1"),
        row("OMI-3", 3, status="in_review"),
        row("OMI-4", 4, parent="OMI-2", depends_on=["OMI-3"]),
        row("OMI-5", 5, parent="OMI-2", depends_on=["OMI-3"]),
    ]
    got = waits_for(items)
    assert got["OMI-2"] == ["OMI-3"]
    assert got["OMI-1"] == ["OMI-3"]


def test_dependency_becoming_done_clears_the_wait():
    items = [row("OMI-1", 1), row("OMI-2", 2, depends_on=["OMI-1"])]
    assert waits_for(items)["OMI-2"] == ["OMI-1"]
    items[0]["status"] = "done"
    assert waits_for(items)["OMI-2"] == []


def test_parent_circle_does_not_hang():
    items = [
        row("OMI-1", 1, "feature", parent="OMI-2"),
        row("OMI-2", 2, "feature", parent="OMI-1"),
        row("OMI-3", 3, status="in_review"),
        row("OMI-4", 4, parent="OMI-1", depends_on=["OMI-3"]),
    ]
    assert waits_for(items)["OMI-1"] == []


def test_a_sub_task_waits_for_its_own_and_group_dependencies_and_a_half_done_group():
    items = [
        row("OMI-1", 1, "feature"),
        row("OMI-2", 2, "task", parent="OMI-1", depends_on=["OMI-6"], stage="running"),
        row("OMI-3", 3, parent="OMI-2", depends_on=["OMI-4", "OMI-6"]),
        row("OMI-4", 4, status="in_progress"),
        row("OMI-5", 5, status="done"),
        row("OMI-6", 6, status="in_review"),
    ]
    assert waits_for(items)["OMI-3"] == ["OMI-2", "OMI-4", "OMI-6"]


def test_a_sub_task_of_a_group_not_half_done_does_not_wait_for_the_group_key():
    items = [
        row("OMI-1", 1, "task", depends_on=["OMI-4"], stage="ready"),
        row("OMI-2", 2, parent="OMI-1", depends_on=["OMI-3"]),
        row("OMI-3", 3, status="in_review"),
        row("OMI-4", 4, status="in_review"),
    ]
    assert waits_for(items)["OMI-2"] == ["OMI-3", "OMI-4"]


def test_a_todo_group_whose_open_sub_tasks_all_wait_waits_for_their_union():
    items = [
        row("OMI-1", 1, "task"),
        row("OMI-2", 2, parent="OMI-1", depends_on=["OMI-4"]),
        row("OMI-3", 3, parent="OMI-1", depends_on=["OMI-4", "OMI-5"]),
        row("OMI-4", 4, status="in_review"),
        row("OMI-5", 5, status="in_progress"),
    ]
    assert waits_for(items)["OMI-1"] == ["OMI-4", "OMI-5"]


def test_a_todo_group_with_a_sub_task_that_does_not_wait_waits_for_nothing():
    items = [
        row("OMI-1", 1, "task"),
        row("OMI-2", 2, parent="OMI-1", depends_on=["OMI-4"]),
        row("OMI-3", 3, parent="OMI-1"),
        row("OMI-4", 4, status="in_review"),
    ]
    assert waits_for(items)["OMI-1"] == []


def test_a_feature_above_a_group_waits_for_what_the_group_waits_for():
    items = [
        row("OMI-1", 1, "feature"),
        row("OMI-2", 2, "task", parent="OMI-1"),
        row("OMI-3", 3, parent="OMI-2", depends_on=["OMI-5"]),
        row("OMI-4", 4, parent="OMI-2", depends_on=["OMI-5"]),
        row("OMI-5", 5, status="in_review"),
    ]
    got = waits_for(items)
    assert got["OMI-2"] == ["OMI-5"]
    assert got["OMI-1"] == ["OMI-5"]
