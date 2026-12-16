from ..domain.placing import default_position, place
from ..domain.profile_rules import check_profile_pins, check_profile_shape, check_unpinned_model
from ..ports import Ports
from ...accounts.domain.account_rules import blank as _blank
from ...shared.domain.errors import BoardError


def add_profile(p: Ports, name: str, role: str, model: str, effort: str, actor: str, harness: str = "claudecode",
                account: str | None = None, level: str = "medium") -> dict:
    name = (name or "").strip()
    if not name:
        raise BoardError("profile name cannot be empty")
    p.profiles.materialize(actor)
    if p.profiles.exists(name):
        raise BoardError(f"profile '{name}' already exists")
    profile = {"name": name, "role": role, "harness": harness, "model": (model or "").strip(), "effort": effort,
               "account": _blank(account), "level": level}
    check_profile_shape(profile, p.accounts.subscription_providers())
    pinned = p.accounts.account(profile["account"]) if profile["account"] else None
    if pinned is not None:
        check_profile_pins(profile, pinned, p.accounts.models(pinned["id"]))
    else:
        check_unpinned_model(profile, [(a, p.accounts.models(a["id"]))
                                       for a in p.accounts.subscription_accounts()])
    group = p.profiles.group(role, level)
    position = default_position(group, pinned)
    p.profiles.insert_profile({"name": name, "role": role, "harness": harness, "model": profile["model"],
                               "effort": effort, "account_id": pinned["id"] if pinned else None,
                               "level": level, "position": position})
    names, _ = place([r["name"] for r in group], name, position)
    p.profiles.number(names)
    p.profiles.log_change(actor, name, "profile", None, role)
    return next(x for x in p.profiles.all_profiles() if x["name"] == name)
