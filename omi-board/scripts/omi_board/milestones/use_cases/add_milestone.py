from ..domain.due_date import check_due_date
from ..ports import Ports
from omi_board.shared.domain.errors import BoardError


def add_milestone(p: Ports, name: str, due_date: str | None) -> dict:
    check_due_date(due_date)
    if p.milestones.exists(name):
        raise BoardError(f"milestone {name} already exists")
    p.milestones.insert_milestone(name, due_date)
    return p.milestones.milestone_dict(p.milestones.require(name))
