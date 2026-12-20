from ..ports import Ports
from ...shared.domain.harnesses import describe
from ...shared.domain.providers import subscriptions
from ...shared.domain.quota_sources import QUOTA_SOURCES


def show(p: Ports, now: str) -> dict:
    """The whole squad configuration, never a secret; each account's `usage` is filled by the accounts port."""
    return {"settings": p.settings.settings_values(), "accounts": p.accounts.accounts_in_show(now),
            "profiles": p.profiles.all_profiles(), "history": p.settings.history(),
            "harnesses": describe(), "subscriptions": subscriptions(),
            "quota_sources": [{"id": source_id, **info, "suggest_hosts": list(info["suggest_hosts"])}
                              for source_id, info in QUOTA_SOURCES.items()]}
