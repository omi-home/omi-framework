"""shared.domain.task_number: a plan's task number, int 5 or str '5.1' (pure)."""
import pytest

from omi_board.shared.domain.errors import BoardError
from omi_board.shared.domain.task_number import group_of, join, order, parse


def test_parse():
    assert parse("5") == 5
    assert parse("5.1") == "5.1"
    assert parse("5.10") == "5.10"
    with pytest.raises(BoardError) as exc:
        parse("5.1.2")
    assert str(exc.value) == "Task 5.1.2: only one level of sub-tasks is allowed"
    for text in ("5.0", "5.01"):
        with pytest.raises(BoardError) as exc:
            parse(text)
        assert str(exc.value) == f"Task {text}: number sub-tasks 5.1, 5.2, and so on"
    for text in ("five", "5.x"):
        with pytest.raises(BoardError) as exc:
            parse(text)
        assert str(exc.value) == f"Task {text}: not a task number"


def test_order():
    assert order(5) == (5, 0)
    assert order("5.1") == (5, 1)
    assert order("5.10") == (5, 10)


def test_join():
    assert join(5, 0) == 5
    assert join(5, 1) == "5.1"
    assert join(5, 10) == "5.10"


def test_group_of():
    assert group_of(5) is None
    assert group_of("5.1") == 5
    assert group_of("5.10") == 5
