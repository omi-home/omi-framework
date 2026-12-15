from ..ports import Ports
from .add_milestone import _dict


def close_milestone(p: Ports, name: str) -> dict:
    row = p.milestones.require(name)
    p.milestones.close(row["id"])
    return _dict(p, p.milestones.require(name))
