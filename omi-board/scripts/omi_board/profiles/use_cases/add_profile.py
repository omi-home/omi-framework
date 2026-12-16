from ..domain.placing import default_position, place
from ..ports import Ports
from ...accounts.domain.account_rules import blank as _blank
from ...shared.domain.errors import BoardError
from .check_profile import check_profile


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
    check_profile(p, profile)
    account_id = p.accounts.account(profile["account"])["id"] if profile["account"] else None
    group = p.profiles.group(role, level)
    pinned = p.accounts.account(profile["account"]) if profile["account"] else None
    pinned_price = None
    if pinned is not None and pinned["kind"] != "subscription":
        pinned_price = (None if pinned["price_input"] is None or pinned["price_output"] is None
                        else pinned["price_input"] + pinned["price_output"])
    position = default_position(group, None if pinned is None else pinned["kind"], pinned_price)
    p.profiles.insert_profile({"name": name, "role": role, "harness": harness, "model": profile["model"],
                               "effort": effort, "account_id": account_id, "level": level, "position": position})
    names, _ = place([r["name"] for r in group], name, position)
    p.profiles.number(names)
    p.profiles.log_change(actor, name, "profile", None, role)
    return next(x for x in p.profiles.all_profiles() if x["name"] == name)
