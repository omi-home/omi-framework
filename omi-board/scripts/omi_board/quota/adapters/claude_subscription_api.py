"""Claude Pro / Max subscription: reads the account's 5-hour and 7-day quota windows (usage endpoint, else a
`max_tokens: 0` /v1/messages call whose answer carries the same windows in its rate-limit headers)."""
import json

from ..domain.claude_usage import READ_COST, parse_ratelimit_headers, parse_usage_response, retry_at
from ...shared.domain.errors import BoardError

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
USAGE_TIMEOUT = 15
MESSAGES_URL = "https://api.anthropic.com/v1/messages"
MESSAGES_TIMEOUT = 30
# Spike S5b: a tiny haiku call answers with the same windows as `rate_limit_event`, in these headers.
MESSAGES_BODY = {"model": "claude-haiku-4-5-20251001", "max_tokens": 0, "messages": [{"role": "user", "content": "ok"}]}


class ClaudeSubscriptionApi:
    """`quota` is the SqliteQuota that keeps when the usage endpoint may be asked again; `opener` defaults to
    urllib.request.urlopen, looked up per call (tests patch the module). urllib loads only when a read runs."""
    READ_COST = READ_COST

    def __init__(self, quota, opener=None):
        self.quota, self.opener = quota, opener

    def _open(self):
        import urllib.request
        return self.opener or urllib.request.urlopen

    def _ask_usage_endpoint(self, account: str, secret: str, now: str) -> list[dict]:
        """Samples from the usage endpoint, or [] (refused, rate limited, offline, unknown shape). A 429 stores when
        the endpoint may be asked again."""
        import urllib.error
        import urllib.request
        request = urllib.request.Request(USAGE_URL, headers={"Authorization": f"Bearer {secret}",
                                                             "anthropic-beta": "oauth-2025-04-20"})
        try:
            with self._open()(request, timeout=USAGE_TIMEOUT) as response:
                if response.status != 200:
                    return []
                return parse_usage_response(json.loads(response.read()))
        except urllib.error.HTTPError as exc:
            with exc:
                code, retry_headers = exc.code, exc.headers
            if code == 429:
                with self.quota.transaction():
                    self.quota.set_usage_retry_after(account, retry_at(now, retry_headers))
            return []
        except (OSError, ValueError):   # URLError, timeout, bad JSON
            return []

    def _ask_messages(self, secret: str) -> list[dict]:
        """Samples from the rate-limit headers of a `max_tokens: 0` /v1/messages call; a 429 carries them too."""
        import urllib.error
        import urllib.request
        request = urllib.request.Request(MESSAGES_URL, data=json.dumps(MESSAGES_BODY).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {secret}",
                                                  "anthropic-version": "2023-06-01",
                                                  "anthropic-beta": "oauth-2025-04-20",
                                                  "content-type": "application/json"})
        try:
            with self._open()(request, timeout=MESSAGES_TIMEOUT) as response:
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

    def read_quota(self, account: str, secret: str, now: str, url: str | None = None) -> tuple[str, list[dict]]:
        """`("endpoint", samples)` from the usage endpoint unless its Retry-After is still ahead or it has nothing,
        else `("read", samples)` from the `max_tokens: 0` call. `url` is ignored: Claude's URLs are fixed. Must run outside
        any transaction."""
        retry = self.quota.usage_retry_after(account)
        if retry is None or retry <= now:
            samples = self._ask_usage_endpoint(account, secret, now)
            if samples:
                return "endpoint", samples
        return "read", self._ask_messages(secret)
