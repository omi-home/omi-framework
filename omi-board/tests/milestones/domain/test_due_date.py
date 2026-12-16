import pytest

from omi_board.milestones.domain.due_date import check_due_date
from omi_board.shared.domain.errors import BoardError


def test_check_due_date_accepts_valid_dates():
    assert check_due_date("2026-12-31") == "2026-12-31"
    assert check_due_date(None) is None


def test_check_due_date_rejects_month_13_with_todays_message():
    with pytest.raises(BoardError) as exc:
        check_due_date("2026-13-01")
    assert str(exc.value) == "due date '2026-13-01' must be YYYY-MM-DD"


def test_check_due_date_rejects_garbage():
    with pytest.raises(BoardError):
        check_due_date("next week")
