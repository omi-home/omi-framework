from ..ports import Ports


def close_milestone(p: Ports, name: str) -> dict:
    row = p.milestones.require(name)
    p.milestones.close(row["id"])
    return p.milestones.milestone_dict(p.milestones.require(name))
