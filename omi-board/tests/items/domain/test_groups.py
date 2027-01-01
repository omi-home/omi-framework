import pytest

from omi_board.items.domain.groups import half_done, is_group, running


@pytest.mark.parametrize("kind,statuses,expected", [
    ("task", ["todo"], True),
    ("bug", ["done", "cancelled"], True),
    ("chore", ["in_progress"], True),
    ("task", ["cancelled"], False),
    ("bug", ["cancelled", "cancelled"], False),
    ("task", [], False),
    ("feature", ["todo"], False),
    ("epic", ["todo"], False),
])
def test_is_group(kind, statuses, expected):
    assert is_group(kind, statuses) is expected


@pytest.mark.parametrize("stage,expected", [
    (None, False),
    ("ready", False),
    ("done", False),
    ("running", True),
    ("fixing", True),
    ("gate", True),
    ("review", True),
    ("merging", True),
    ("waiting", True),
])
def test_half_done(stage, expected):
    assert half_done(stage) is expected


@pytest.mark.parametrize("stage,status,expected", [
    ("running", "in_progress", True),
    ("fixing", "in_progress", True),
    ("gate", "in_review", True),
    ("review", "in_review", True),
    ("merging", "in_review", True),
    ("running", "blocked", False),
    ("gate", "blocked", False),
    (None, "todo", False),
    ("ready", "todo", False),
    ("done", "done", False),
    ("waiting", "todo", False),
])
def test_running(stage, status, expected):
    assert running(stage, status) is expected
