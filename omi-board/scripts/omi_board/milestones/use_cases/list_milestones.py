from ..ports import Ports
from .add_milestone import _dict


def list_milestones(p: Ports) -> list[dict]:
    return [_dict(p, r) for r in p.milestones.all_rows()]
