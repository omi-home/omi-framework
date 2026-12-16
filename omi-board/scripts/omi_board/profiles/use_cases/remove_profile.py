from ..domain.profile_rules import check_profiles
from ..ports import Ports


def remove_profile(p: Ports, name: str, actor: str) -> None:
    p.profiles.materialize(actor)
    row = p.profiles.profile_row(name)
    p.profiles.delete_profile(row["id"])
    p.profiles.number([r["name"] for r in p.profiles.group(row["role"], row["level"])])
    p.profiles.log_change(actor, name, "profile", row["role"], None)
    everyone = p.profiles.all_profiles()
    providers, pins, subscriptions = p.accounts.check_inputs(
        [x["account"] for x in everyone if x["account"]])
    check_profiles(everyone, providers, pins, subscriptions)
