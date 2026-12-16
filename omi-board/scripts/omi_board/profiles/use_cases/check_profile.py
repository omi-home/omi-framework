"""check_profiles: the whole squad configuration's checks, through the domain rule."""
from ..domain.profile_rules import check_profiles as check_profiles_domain
from ..ports import Ports


def check_profiles(p: Ports) -> None:
    everyone = p.profiles.all_profiles()
    check_profiles_domain(everyone, *p.accounts.check_inputs(everyone))
