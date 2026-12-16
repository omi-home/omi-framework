"""check_profiles: the whole squad configuration's checks, through the domain rule."""
from ..domain.profile_rules import check_profiles as check_profiles_domain
from ..ports import Ports


def check_profiles(p: Ports) -> None:
    everyone = p.profiles.all_profiles()
    providers, pins, subscriptions = p.accounts.check_inputs(
        [x["account"] for x in everyone if x["account"]])
    check_profiles_domain(everyone, providers, pins, subscriptions)
