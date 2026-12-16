from ..domain.placing import default_position, place
from ..domain.profile_rules import check_profile_pins, check_profile_shape, check_required_roles, check_unpinned_model
from ..ports import Ports
from ...accounts.domain.account_rules import blank as _blank
from ...shared.domain.errors import BoardError


def edit_profile(p: Ports, name: str, actor: str, **fields) -> dict:
    allowed = {"role", "harness", "model", "effort", "account", "rename", "level", "enabled"}
    unknown = set(fields) - allowed
    if unknown:
        raise BoardError(f"cannot edit profile field {', '.join(sorted(unknown))}")
    p.profiles.materialize(actor)
    row = p.profiles.profile_row(name)
    old = next(x for x in p.profiles.all_profiles() if x["name"] == name)
    new = dict(old)
    for key in ("role", "harness", "model", "effort", "level"):
        if key in fields:
            new[key] = (fields[key] or "").strip()
    if "account" in fields:
        new["account"] = _blank(fields["account"])
    if "enabled" in fields:
        new["enabled"] = bool(fields["enabled"])
    if fields.get("rename") is not None and fields["rename"].strip() != name:
        new["name"] = fields["rename"].strip()
        if not new["name"]:
            raise BoardError("profile name cannot be empty")
        if p.profiles.exists(new["name"]):
            raise BoardError(f"profile '{new['name']}' already exists")
    check_profile_shape(new, p.accounts.subscription_providers())
    if new["enabled"]:
        if new["account"] is not None:
            account = p.accounts.account(new["account"])
            check_profile_pins(new, account, p.accounts.models(account["id"]))
        else:
            check_unpinned_model(new, [(a, p.accounts.models(a["id"]))
                                       for a in p.accounts.subscription_accounts()])
    changes = {k: new[k] for k in ("role", "harness", "model", "effort", "level") if new[k] != old[k]}
    if new["enabled"] != old["enabled"]:
        changes["enabled"] = int(new["enabled"])
    if new["account"] != old["account"]:
        changes["account_id"] = p.accounts.account(new["account"])["id"] if new["account"] else None
    if new["name"] != name:
        changes["name"] = new["name"]
    p.profiles.update_profile(row["id"], **changes)
    if (new["role"], new["level"]) != (old["role"], old["level"]):   # it joins its new group at the default place
        p.profiles.number([r["name"] for r in p.profiles.group(old["role"], old["level"], without=new["name"])])
        group = p.profiles.group(new["role"], new["level"], without=new["name"])
        pinned = p.accounts.account(new["account"]) if new["account"] else None
        position = default_position(group, pinned)
        names, _ = place([r["name"] for r in group], new["name"], position)
        p.profiles.number(names)
    new = next(x for x in p.profiles.all_profiles() if x["name"] == new["name"])
    for key in ("role", "harness", "model", "effort", "account", "level", "position", "enabled", "name"):
        p.profiles.log_change(actor, name, key, old[key], new[key])
    for profile in p.profiles.all_profiles():
        check_profile_shape(profile, p.accounts.subscription_providers())
        if profile["enabled"]:   # an off profile's model and pin are checked when it is turned on
            if profile["account"] is not None:
                account = p.accounts.account(profile["account"])
                check_profile_pins(profile, account, p.accounts.models(account["id"]))
            else:
                check_unpinned_model(profile, [(a, p.accounts.models(a["id"]))
                                               for a in p.accounts.subscription_accounts()])
    check_required_roles(p.profiles.all_profiles())
    return new
