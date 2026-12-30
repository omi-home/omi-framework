"""OpenCode Go plan: one `GET` of the plan's usage; its rolling (5-hour), weekly and monthly windows are kept."""
from .http_json import fetch_json, number
from ...shared.adapters.user_agent import user_agent
from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import utc_stamp

WINDOWS = {"rolling": "five_hour", "weekly": "weekly", "monthly": "monthly"}


def _sample(window: str, data) -> dict | None:
    """The window's sample; None when the answer has no such window or its percent is not a number."""
    percent = number(data.get("percent")) if isinstance(data, dict) else None
    if percent is None:
        return None
    try:
        reset = utc_stamp(data.get("resetsAt"))
    except (BoardError, OverflowError):   # missing, not ISO or without a timezone
        reset = None
    return {"window": window, "utilization": percent / 100, "resets_at": reset,
            "status": "rejected" if data.get("status") == "rate-limited" else "allowed"}


class OpencodeGoUsageApi:
    """`opener` defaults to urllib.request.urlopen; urllib loads only when a read runs."""

    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def read_quota(self, account: str, secret: str, now: str, url: str | None = None) -> tuple[str, list[dict]]:
        import urllib.request
        if not url or not url.startswith("https://"):
            raise BoardError("opencode-go: no usage URL: set quota_url")
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}",
                                                       "User-Agent": user_agent()})
        data = fetch_json(self.opener, request, "opencode-go")
        usage = data.get("usage") if isinstance(data, dict) else None
        if not isinstance(usage, dict):
            usage = {}
        samples = [s for name, window in WINDOWS.items() if (s := _sample(window, usage.get(name))) is not None]
        if not samples:
            raise BoardError("opencode-go: no usage window in the answer")
        return "endpoint", samples
