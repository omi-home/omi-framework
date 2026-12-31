import pytest

from omi_board.items.domain.catalog import (
    EPIC_CHILD_KINDS,
    check_parent,
    check_value,
    effective_level,
    shown_status,
    tagged,
)
from omi_board.shared.domain.errors import BoardError


def test_check_value_rejects_a_value_outside_allowed():
    check_value("kind", "task", ("task", "bug"))
    check_value("kind", None, ("task", "bug"))
    with pytest.raises(BoardError) as exc:
        check_value("kind", "nope", ("task", "bug"))
    assert str(exc.value) == "kind 'nope' must be one of task|bug"


def test_effective_level_prefers_level_then_risk_then_low():
    assert effective_level("high", "low") == "high"
    assert effective_level(None, "medium") == "medium"
    assert effective_level(None, None) == "low"


def test_tagged_uses_the_kind_tag():
    assert tagged("feature", "Login") == "[FR] Login"
    assert tagged("task", "Fix") == "[Task] Fix"
    assert tagged("story", "X") == "[story] X"


def test_check_parent_epic_cannot_have_a_parent():
    row = {"kind": "feature", "key": "OMI-2"}
    with pytest.raises(BoardError) as exc:
        check_parent("epic", row)
    assert str(exc.value) == "an epic cannot have a parent"


def test_check_parent_task_cannot_be_in_epic():
    row = {"kind": "epic", "key": "OMI-1"}
    with pytest.raises(BoardError) as exc:
        check_parent("task", row)
    assert str(exc.value) == (
        "a task cannot be in epic OMI-1: an epic holds only feature, nfr, change; "
        "put it under one of those"
    )
    for kind in EPIC_CHILD_KINDS:
        check_parent(kind, row)


def test_check_parent_no_parent_is_allowed():
    check_parent("epic", None)
    check_parent("task", None)
    check_parent("task", {"kind": "feature", "key": "OMI-2"})


def test_shown_status_derives_ready_and_waiting_for_todo():
    assert shown_status({"status": "todo", "waits_for": []}) == "ready"
    assert shown_status({"status": "todo", "waits_for": ["OMI-1"]}) == "waiting"
    assert shown_status({"status": "todo"}) == "ready"


@pytest.mark.parametrize("status", ["in_progress", "in_review", "in_qc", "done", "blocked", "cancelled"])
def test_shown_status_keeps_other_statuses(status):
    assert shown_status({"status": status, "waits_for": ["OMI-1"]}) == status
