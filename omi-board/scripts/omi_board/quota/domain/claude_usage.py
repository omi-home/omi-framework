"""Claude Pro / Max quota windows: the 5-hour and 7-day windows, and the samples read from a `rate_limit_event`,
the usage endpoint's answer or the `anthropic-ratelimit-unified-*` headers of a /v1/messages answer."""
from datetime import timedelta

from ...shared.domain.stamps import epoch, parse_stamp, stamp

WINDOWS = {"five_hour": timedelta(hours=5), "seven_day": timedelta(days=7)}
READ_COST = "~8 input tokens per read"
UTILIZATION_SCALE = 1   # spike S4: `utilization` is a fraction (0.85 = 85 %); 100 if it ever turns into percent
ALLOWED = ("allowed", "allowed_warning")
USAGE_RETRY_DEFAULT = 3600   # a 429 without a usable Retry-After
HEADER_WINDOWS = {"5h": "five_hour", "7d": "seven_day"}


def sample(window, data) -> dict | None:
    """Any window, known or not: an unknown one (seven_day_opus) is never stored but its limit still rests."""
    if not isinstance(data, dict) or not isinstance(data.get("status"), str):
        return None
    utilization = data.get("utilization")
    if utilization is None and data["status"] not in ALLOWED:
        utilization = UTILIZATION_SCALE   # a hit limit without a number is a full window
    if not isinstance(utilization, (int, float)) or isinstance(utilization, bool):
        return None
    return {"window": window, "utilization": utilization / UTILIZATION_SCALE, "resets_at": epoch(data.get("resetsAt")),
            "status": data["status"]}


def parse_usage_response(data) -> list[dict]:
    """Samples from a 200 of GET /api/oauth/usage. Spike S5 never saw one (only 429), so no field is known yet."""
    return []


def parse_ratelimit_headers(headers) -> list[dict]:
    """Samples from the `anthropic-ratelimit-unified-{5h,7d}-*` headers of a /v1/messages answer (spike S5b)."""
    out = []
    for short, window in HEADER_WINDOWS.items():
        get = lambda field: headers.get(f"anthropic-ratelimit-unified-{short}-{field}")
        try:
            utilization = None if get("utilization") is None else float(get("utilization"))
            reset = None if get("reset") is None else float(get("reset"))
        except ValueError:
            continue
        found = sample(window, {"utilization": utilization, "resetsAt": reset, "status": get("status")})
        if found is not None:
            out.append(found)
    return out


def _retry_after(headers) -> int:
    value = (headers.get("Retry-After") or "").strip() if headers is not None else ""
    return int(value) if value.isdecimal() else USAGE_RETRY_DEFAULT


def retry_at(now: str, headers) -> str:
    """When the usage endpoint may be asked again after a 429 with these headers."""
    return stamp(parse_stamp(now) + timedelta(seconds=_retry_after(headers)))
