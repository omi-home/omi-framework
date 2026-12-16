from ..domain.profile_rules import check_profiles
from .check_profile import check_inputs
from ..ports import Ports


def remove_profile(p: Ports, name: str, actor: str) -> None:
    p.profiles.materialize(actor)
    row = p.profiles.profile_row(name)
    p.profiles.delete_profile(row["id"])
    p.profiles.number([r["name"] for r in p.profiles.group(row["role"], row["level"])])
    p.profiles.log_change(actor, name, "profile", row["role"], None)
    everyone = p.profiles.all_profiles()
    check_profiles(everyone, *check_inputs(p, everyone))
