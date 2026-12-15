from ..ports import Ports


def list_milestones(p: Ports) -> list[dict]:
    return [p.milestones.milestone_dict(r) for r in p.milestones.all_rows()]
