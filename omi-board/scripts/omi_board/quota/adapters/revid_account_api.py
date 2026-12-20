"""revid.ai key balance: one `GET {base_url}/account`; only the credits, their value, the plan and the rate limits
are kept (the answer also holds an email and the key, which are never read)."""
import json

from ...shared.domain.errors import BoardError

TIMEOUT = 15


class RevidAccountApi:
    """`opener` defaults to urllib.request.urlopen; urllib loads only when a read runs."""

    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def read_quota(self, account: str, secret: str, now: str, url: str | None = None) -> tuple[str, list[dict]]:
        import urllib.error
        import urllib.request
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}"})
        try:
            with (self.opener or urllib.request.urlopen)(request, timeout=TIMEOUT) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            with exc:
                raise BoardError(f"revid: HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise BoardError(f"revid: request failed ({type(exc.reason).__name__})") from None
        except ValueError:
            raise BoardError("revid: answer is not JSON") from None
        except OSError as exc:
            raise BoardError(f"revid: request failed ({type(exc).__name__})") from None
        credits = data.get("credits") if isinstance(data, dict) else None
        if isinstance(credits, bool) or not isinstance(credits, (int, float)):
            raise BoardError("revid: no numeric credits in the answer")
        return "endpoint", [{"shape": "balance", "amount": float(credits), "unit": "credits", "limit": None,
                             "money": data.get("value_vnd"), "currency": "VND", "plan": data.get("goi"),
                             "limits": {"per_minute": data.get("rate_per_minute"),
                                        "concurrent": data.get("rate_concurrent")},
                             "expires_at": None}]
