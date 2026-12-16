from datetime import date

from omi_board.shared.domain.errors import BoardError


def check_due_date(due_date):
    if due_date is not None:
        try:
            date.fromisoformat(due_date)
        except ValueError:
            raise BoardError(f"due date '{due_date}' must be YYYY-MM-DD") from None
    return due_date
