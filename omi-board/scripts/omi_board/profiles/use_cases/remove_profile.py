from ..domain.profile_rules import check_profile_pins, check_profile_shape, check_required_roles, check_unpinned_model
from ..ports import Ports


def remove_profile(p: Ports, name: str, actor: str) -> None:
    p.profiles.materialize(actor)
    row = p.profiles.profile_row(name)
    p.profiles.delete_profile(row["id"])
    p.profiles.number([r["name"] for r in p.profiles.group(row["role"], row["level"])])
    p.profiles.log_change(actor, name, "profile", row["role"], None)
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
