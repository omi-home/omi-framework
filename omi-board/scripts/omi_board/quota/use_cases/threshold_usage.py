from ..domain.claude_usage import WINDOWS
from ..ports import Ports
from ...shared.domain.stamps import utc_stamp


def threshold_usage(p: Ports, now: str) -> dict[str, float]:
    """Account → the highest utilization of its current windows (accounts with none are left out: unknown)."""
    now, usage = utc_stamp(now), {}
    for r in p.quota.accounts():
        values = [s["utilization"] for s in (p.quota.live_sample(r["id"], w, now) for w in WINDOWS) if s]
        if values:
            usage[r["name"]] = max(values)
    return usage
