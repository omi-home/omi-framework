"""Claude Pro / Max subscription: reads the account's 5-hour and 7-day quota windows (usage endpoint, else a
`max_tokens: 0` /v1/messages call whose answer carries the same windows in its rate-limit headers)."""
import json
from datetime import datetime, timedelta, timezone

from .. import squad_config
from ..shared.adapters.sqlite.connection import transaction, update_row
from ..shared.domain.errors import BoardError

WINDOWS = {"five_hour": timedelta(hours=5), "seven_day": timedelta(days=7)}
READ_COST = "~8 input tokens per read"
UTILIZATION_SCALE = 1   # spike S4: `utilization` is a fraction (0.85 = 85 %); 100 if it ever turns into percent
ALLOWED = ("allowed", "allowed_warning")
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
USAGE_TIMEOUT = 15
USAGE_RETRY_DEFAULT = 3600   # a 429 without a usable Retry-After
MESSAGES_URL = "https://api.anthropic.com/v1/messages"
MESSAGES_TIMEOUT = 30
# Spike S5b: a tiny haiku call answers with the same windows as `rate_limit_event`, in these headers.
MESSAGES_BODY = {"model": "claude-haiku-4-5-20251001", "max_tokens": 0, "messages": [{"role": "user", "content": "ok"}]}
HEADER_WINDOWS = {"5h": "five_hour", "7d": "seven_day"}


def _stamp(moment: datetime) -> str:
    return squad_config.utc_stamp(moment.isoformat())


def _parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def epoch(value) -> str | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return _stamp(datetime.fromtimestamp(value, timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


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


def _ask_usage_endpoint(conn, account: str, secret: str, now: str, opener) -> list[dict]:
    """Samples from the usage endpoint, or [] (refused, rate limited, offline, unknown shape). A 429 stores when
    the endpoint may be asked again."""
    import urllib.error
    import urllib.request
    request = urllib.request.Request(USAGE_URL, headers={"Authorization": f"Bearer {secret}",
                                                         "anthropic-beta": "oauth-2025-04-20"})
    try:
        with opener(request, timeout=USAGE_TIMEOUT) as response:
            if response.status != 200:
                return []
            return parse_usage_response(json.loads(response.read()))
    except urllib.error.HTTPError as exc:
        with exc:
            code, retry_headers = exc.code, exc.headers
        if code == 429:
            retry = _stamp(_parse_stamp(now) + timedelta(seconds=_retry_after(retry_headers)))
            with transaction(conn):
                update_row(conn, "accounts", squad_config._account(conn, account)["id"],
                                 usage_retry_after=retry)
        return []
    except (OSError, ValueError):   # URLError, timeout, bad JSON
        return []


def _ask_messages(secret: str, opener) -> list[dict]:
    """Samples from the rate-limit headers of a `max_tokens: 0` /v1/messages call; a 429 carries them too."""
    import urllib.error
    import urllib.request
    request = urllib.request.Request(MESSAGES_URL, data=json.dumps(MESSAGES_BODY).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {secret}", "anthropic-version": "2023-06-01",
                                              "anthropic-beta": "oauth-2025-04-20",
                                              "content-type": "application/json"})
    try:
        with opener(request, timeout=MESSAGES_TIMEOUT) as response:
            status, headers = response.status, response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            status, headers = exc.code, exc.headers
    except urllib.error.URLError as exc:
        raise BoardError(f"probe request failed: {exc.reason}") from None
    except OSError as exc:   # timeout, reset connection
        raise BoardError(f"probe request failed: {type(exc).__name__}") from None
    samples = parse_ratelimit_headers(headers) if headers is not None else []
    if not samples:
        raise BoardError(f"no rate-limit headers in the probe answer (HTTP {status})")
    return samples


def read_quota(conn, account: str, secret: str, now: str, opener) -> tuple[str, list[dict]]:
    """`("endpoint", samples)` from the usage endpoint unless its Retry-After is still ahead or it has nothing,
    else `("read", samples)` from the `max_tokens: 0` call. `conn` must not be in a transaction."""
    row = squad_config._account(conn, account)
    if row["usage_retry_after"] is None or row["usage_retry_after"] <= now:
        samples = _ask_usage_endpoint(conn, account, secret, now, opener)
        if samples:
            return "endpoint", samples
    return "read", _ask_messages(secret, opener)
