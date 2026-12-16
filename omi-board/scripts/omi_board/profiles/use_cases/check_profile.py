"""check_profile / check_profiles: a profile's shape, then its pin and model against the accounts."""
from ..domain.defaults import REQUIRED_ROLES
from ..domain.profile_rules import check_profile_shape
from ..ports import Ports
from ...accounts.domain.account_rules import usable_by as _usable_by
from ...shared.domain.errors import BoardError


def check_profile(p: Ports, profile: dict) -> None:
    """A profile's shape, then its pin and model against the current accounts; the error names the profile and cause."""
    check_profile_shape(profile, p.accounts.usable_accounts())
    name = profile["name"]
    if profile["account"] is not None:
        account = p.accounts.account(profile["account"])
        if not _usable_by(account, profile["harness"]):
            what = "a subscription" if account["kind"] == "subscription" else f"protocol {account['protocol']}"
            raise BoardError(f"profile {name}: harness {profile['harness']} cannot use account '{account['name']}'"
                             f" ({what})")
        if profile["model"] not in p.accounts.models(account["id"]):
            raise BoardError(f"profile {name}: model '{profile['model']}' is not in account '{account['name']}' models")
        return
    for account in p.accounts.subscription_accounts():
        if profile["model"] not in p.accounts.models(account["id"]):
            raise BoardError(f"profile {name}: model '{profile['model']}' is not in subscription '{account['name']}'"
                             " models (an unpinned profile's model must be on every enabled subscription)")


def check_profiles(p: Ports) -> None:
    for profile in p.profiles.all_profiles():
        if profile["enabled"]:   # an off profile's model and pin are checked when it is turned on
            check_profile(p, profile)
        else:
            check_profile_shape(profile, p.accounts.usable_accounts())
    for role in REQUIRED_ROLES:
        if not any(profile["role"] == role for profile in p.profiles.all_profiles()):
            raise BoardError(f"omi-squad needs at least one {role} profile")
