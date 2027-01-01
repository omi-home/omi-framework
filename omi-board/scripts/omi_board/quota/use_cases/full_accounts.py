from ..domain.samples import WINDOWS
from ..ports import Ports
from ...shared.domain.stamps import utc_stamp


def full_accounts(p: Ports, now: str) -> dict[str, str]:
    """Enabled subscriptions with a live window at or above quota_threshold → the latest reset of those windows."""
    settings = p.accounts.settings()
    if settings["quota_stop"] != "on" or settings["quota_threshold"] >= 100:
        return {}
    now = utc_stamp(now)
    threshold = settings["quota_threshold"] / 100
    full = {}
    for row in p.quota.enabled_accounts():
        if row["kind"] != "subscription":
            continue
        resets = [s["resets_at"] for w in WINDOWS
                  if (s := p.quota.live_sample(row["id"], w, now)) and s["utilization"] >= threshold]
        if resets:
            full[row["name"]] = max(resets)
    return full
