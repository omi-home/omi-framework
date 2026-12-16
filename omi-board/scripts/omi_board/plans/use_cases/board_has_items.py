"""board_has_items: whether the board already holds any item (import-plan backs up only then)."""
from ..ports import Ports


def has_items(p: Ports) -> bool:
    return p.plans.has_items()
