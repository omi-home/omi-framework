from ..domain.off_hours import normal_off_hours
from ..domain.placing import default_position
from ..domain.profile_rules import check_profile
from .check_profile import check_inputs
from ..ports import Ports
from ...accounts.domain.account_rules import blank as _blank
from ...shared.domain.errors import BoardError
from ...shared.domain.ordering import place


def add_profile(p: Ports, name: str, role: str, model: str, effort: str, actor: str, harness: str = "claudecode",
                account: str | None = None, level: str = "medium", off_hours: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise BoardError("profile name cannot be empty")
    off_hours = normal_off_hours(off_hours)
    p.profiles.materialize(actor)
    if p.profiles.exists(name):
        raise BoardError(f"profile '{name}' already exists")
    profile = {"name": name, "role": role, "harness": harness, "model": (model or "").strip(), "effort": effort,
               "account": _blank(account), "level": level}
    check_profile(profile, *check_inputs(p, [profile]))
    pinned = p.accounts.account(profile["account"]) if profile["account"] else None
    group = p.profiles.group(role, level)
    position = default_position(group, pinned)
    p.profiles.insert_profile({"name": name, "role": role, "harness": harness, "model": profile["model"],
                               "effort": effort, "account_id": pinned["id"] if pinned else None,
                               "level": level, "position": position, "off_hours": off_hours})
    names, _ = place([r["name"] for r in group], name, position)
    p.profiles.number(names)
    p.profiles.log_change(actor, name, "profile", None, role)
    return next(x for x in p.profiles.all_profiles() if x["name"] == name)
