from ..ports import Ports
from ...shared.domain.errors import BoardError
from ...shared.domain.ordering import place


def move_profile(p: Ports, name: str, position, actor: str) -> dict:
    """Move a profile to `position` (1-based) inside its role + level; the others shift."""
    p.profiles.materialize(actor)
    row = p.profiles.profile_row(name)
    if isinstance(position, bool) or not str(position).strip().isdecimal() or int(position) < 1:
        raise BoardError(f"position '{position}' must be a whole number ≥ 1")
    names, new = place([r["name"] for r in p.profiles.group(row["role"], row["level"], without=name)],
                       name, int(position))
    p.profiles.number(names)
    p.profiles.log_change(actor, name, "position", row["position"], new)
    return next(x for x in p.profiles.all_profiles() if x["name"] == name)
