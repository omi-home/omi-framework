"""HuyIDE key usage: one `POST` of the key to the web page's own API; only the token quota, the plan, the expiry and
the hourly/weekly windows are kept (the answer also holds the key's name and recent requests, which are never read)."""
import json

from .http_json import fetch_json, number
from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import epoch, utc_stamp


def _text(value):
    return value if isinstance(value, str) else None


def _stamp(value):
    """A time string as a board stamp; None when it is not a str, not ISO or has no timezone."""
    if not isinstance(value, str):
        return None
    try:
        return utc_stamp(value)
    except (BoardError, OverflowError):
        return None


def _window(name, quota, used_key, quota_key, reset_key):
    limit, used = number(quota.get(quota_key)), number(quota.get(used_key))
    if limit is None or limit <= 0 or used is None:
        return None
    reset = quota.get(reset_key)
    reset = _stamp(reset) if isinstance(reset, str) else epoch(reset)
    return {"window": name, "utilization": used / limit, "resets_at": reset,
            "status": "rejected" if used >= limit else "allowed"}


class HuyideKeyUsageApi:
    """`opener` defaults to urllib.request.urlopen; urllib loads only when a read runs."""

    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def read_quota(self, account: str, secret: str, now: str, url: str | None = None) -> tuple[str, list[dict]]:
        import urllib.request
        if not url or not url.startswith("https://"):
            raise BoardError("huyide: no key-usage URL: set quota_url")
        body = json.dumps({"key": secret, "days": 1, "recentLimit": 5, "timezone": "UTC"}).encode()
        request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
        data = fetch_json(self.opener, request, "huyide")
        if not isinstance(data, dict):
            raise BoardError("huyide: unexpected answer")
        if data.get("ok") is not True:
            raise BoardError("huyide: the read was refused")
        if data.get("isValid") is not True:
            raise BoardError("huyide: the key is not valid")
        if data.get("status") != "active":
            raise BoardError("huyide: the key is not active")
        quota = data.get("quota")
        remaining = number(quota.get("tokensRemaining")) if isinstance(quota, dict) else None
        if remaining is None:
            raise BoardError("huyide: no finite tokensRemaining in the answer")
        token_limit = number(quota.get("tokenLimit"))
        bonus = number(quota.get("bonusTokens")) or 0
        samples = [{"shape": "balance", "amount": float(remaining), "unit": "tokens",
                    "limit": None if token_limit is None else token_limit + bonus, "money": None, "currency": None,
                    "plan": _text(data.get("planTier")),
                    "limits": {"per_minute": None, "concurrent": None},  # the store reads both keys
                    "expires_at": _stamp(data.get("expiresAt"))}]
        for name, prefix in (("hourly", "hourly"), ("weekly", "weekly")):
            window = _window(name, quota, f"{prefix}Used", f"{prefix}Quota", f"{prefix}ResetAt")
            if window is not None:
                samples.append(window)
        return "endpoint", samples
