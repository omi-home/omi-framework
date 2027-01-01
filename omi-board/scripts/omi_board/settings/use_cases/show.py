from ..ports import Ports
from ...profiles.domain.off_hours import off_until
from ...shared.domain.harnesses import describe
from ...shared.domain.providers import subscriptions
from ...shared.domain.quota_sources import QUOTA_SOURCES, suggest_source
from ...shared.domain.stamps import parse_stamp, stamp


def show(p: Ports, now: str) -> dict:
    """The whole squad configuration, never a secret; each account's `usage` is filled by the accounts port."""
    accounts = [{**a, "suggested_source": suggest_source(a["base_url"])
                 if a["kind"] == "api" and a["enabled"] and a["quota_source"] is None else None}
                for a in p.accounts.accounts_in_show(now)]
    moment = parse_stamp(now).astimezone()
    profiles = [{**prof, "off_until": stamp(end) if (end := off_until(prof.get("off_hours"), moment)) else None}
                for prof in p.profiles.all_profiles()]
    return {"settings": p.settings.settings_values(), "accounts": accounts,
            "profiles": profiles, "history": p.settings.history(),
            "harnesses": describe(), "subscriptions": subscriptions(),
            "quota_sources": [{"id": source_id, **info, "suggest_hosts": list(info["suggest_hosts"])}
                              for source_id, info in QUOTA_SOURCES.items()]}
