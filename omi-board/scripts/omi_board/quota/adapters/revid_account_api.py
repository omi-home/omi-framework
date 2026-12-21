"""revid.ai key balance: one `GET {base_url}/account`; only the credits, their value, the plan and the rate limits
are kept (the answer also holds an email and the key, which are never read)."""
from .http_json import fetch_json, number
from ...shared.domain.errors import BoardError


class RevidAccountApi:
    """`opener` defaults to urllib.request.urlopen; urllib loads only when a read runs."""

    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def read_quota(self, account: str, secret: str, now: str, url: str | None = None) -> tuple[str, list[dict]]:
        import urllib.request
        if not url or not url.startswith("https://"):
            raise BoardError("revid: no account URL: set base_url or quota_url")
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}"})
        data = fetch_json(self.opener, request, "revid")
        credits = data.get("credits") if isinstance(data, dict) else None
        if number(credits) is None:
            raise BoardError("revid: no finite numeric credits in the answer")
        return "endpoint", [{"shape": "balance", "amount": float(credits), "unit": "credits", "limit": None,
                             "money": number(data.get("value_vnd")), "currency": "VND",
                             "plan": data["goi"] if isinstance(data.get("goi"), str) else None,
                             "limits": {"per_minute": number(data.get("rate_per_minute")),
                                        "concurrent": number(data.get("rate_concurrent"))},
                             "expires_at": None}]
