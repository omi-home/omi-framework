from ..ports import Ports
from ...shared.domain.harnesses import describe
from ...shared.domain.providers import subscriptions


def show(p: Ports, now: str) -> dict:
    """The whole squad configuration, never a secret; each account's `usage` is filled by the accounts port."""
    return {"settings": p.settings.settings_values(), "accounts": p.profiles.accounts_in_show(now),
            "profiles": p.profiles.all_profiles(), "history": p.settings.history(),
            "harnesses": describe(), "subscriptions": subscriptions()}
