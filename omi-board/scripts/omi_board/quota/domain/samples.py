"""Quota samples: how long they are kept, what a hit limit rests, a sample's answer shape, and which accounts the
poller should read now."""
from datetime import timedelta

from .claude_usage import ALLOWED, WINDOWS
from ...shared.domain.stamps import parse_stamp, stamp, utc_stamp

KEEP_SAMPLES = timedelta(days=8)
REST_WITHOUT_RESET = timedelta(hours=1)


def known(samples: list[dict]) -> list[dict]:
    """The samples of the windows the board stores."""
    return [s for s in samples if s["window"] in WINDOWS]


def prune_before(now: str) -> str:
    """Samples observed before this stamp are dropped."""
    return stamp(parse_stamp(now) - KEEP_SAMPLES)


def limit(samples: list[dict], resting_until: str | None, now: str) -> tuple[dict, dict | None]:
    """The answer for these samples and the rest they ask for, or None: on a hit limit (any window) rest until the
    latest limited window resets (an hour without a reset), unless the account already rests longer."""
    limited = [s for s in samples if s["status"] not in ALLOWED]
    if not limited:
        return {"limited": False, "resets_at": None}, None
    default = stamp(parse_stamp(now) + REST_WITHOUT_RESET)
    until, worst = max(((s["resets_at"] or default, s) for s in limited), key=lambda pair: pair[0])
    rest = None
    if resting_until is None or resting_until <= now or resting_until < until:
        rest = {"until": until, "error": f"usage limit: {worst['window']} {worst['status']}"}
    return {"limited": True, "resets_at": until}, rest


def sample_out(r) -> dict:
    return {"utilization": r["utilization"], "resets_at": r["resets_at"], "status": r["status"],
            "observed_at": r["observed_at"], "source": r["source"]}


def window_start(resets_at: str, length: timedelta) -> str:
    return stamp(parse_stamp(resets_at) - length)


def resting(row, now: str) -> bool:
    return row["resting_until"] is not None and row["resting_until"] > now


def is_due(row, tried: str | None, has_read: bool, now: str, minutes: int) -> bool:
    """An account (row with `newest`, its newest sample's stamp) with a provider read and a secret, not resting,
    whose newest sample (if any) and the poller's last try (if any) are at least `minutes` old."""
    if not has_read or row["secret"] is None or resting(row, now):
        return False
    cutoff = stamp(parse_stamp(now) - timedelta(minutes=minutes))
    return (row["newest"] is None or row["newest"] <= cutoff) and (tried is None or utc_stamp(tried) <= cutoff)
