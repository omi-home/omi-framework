"""check_profiles: the whole squad configuration's checks, through the domain rule."""
from ...shared.domain.errors import BoardError
from ..domain.profile_rules import check_profiles as check_profiles_domain
from ..ports import Ports


def check_inputs(p: Ports, profiles):
    pins = {}
    for name in dict.fromkeys(x["account"] for x in profiles if x["account"]):
        try:
            row = p.accounts.account(name)
        except BoardError:
            continue   # unknown name: the domain raises unknown-account after the shape check
        pins[name] = (row, p.accounts.models_for(row["id"]))
    subscriptions = [(row, p.accounts.models_for(row["id"])) for row in p.accounts.subscription_accounts()]
    return p.accounts.providers(), pins, subscriptions


def check_profiles(p: Ports) -> None:
    everyone = p.profiles.all_profiles()
    check_profiles_domain(everyone, *check_inputs(p, everyone))
