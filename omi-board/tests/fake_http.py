"""A fake urlopen for the quota and accounts tests: answers per URL, keeps every request and answer."""
import email.message
import io
import urllib.error

from omi_board.quota.adapters.claude_subscription_api import MESSAGES_URL, USAGE_URL

MESSAGES_HEADERS = {"anthropic-ratelimit-unified-5h-utilization": "0.02",
                    "anthropic-ratelimit-unified-5h-status": "allowed",
                    "anthropic-ratelimit-unified-5h-reset": "1796648400",
                    "anthropic-ratelimit-unified-7d-utilization": "0.78",
                    "anthropic-ratelimit-unified-7d-status": "allowed_warning",
                    "anthropic-ratelimit-unified-7d-reset": "1797138000",
                    "anthropic-ratelimit-unified-status": "allowed"}


def _message(headers) -> email.message.Message:
    out = email.message.Message()
    for key, value in headers.items():
        out[key] = value
    return out


def _http_error(url, code, headers):
    return urllib.error.HTTPError(url, code, "refused", _message(headers), io.BytesIO(b"{}"))


class _Response(io.BytesIO):
    """A urlopen answer: status, headers, a body, and whether it was closed."""
    def __init__(self, status, headers):
        super().__init__(b"{}")
        self.status, self.headers = status, _message(headers)


class FakeHttp:
    """An opener answering the usage and messages URLs from factories; keeps every request and answer."""
    def __init__(self, usage, messages):
        self.routes = {USAGE_URL: usage, MESSAGES_URL: messages}
        self.calls, self.answers = [], []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, dict(req.header_items()), timeout, req.get_method(), req.data))
        answer = self.routes[req.full_url]()
        if isinstance(answer, io.IOBase) or isinstance(answer, urllib.error.HTTPError):
            self.answers.append(answer)
        if isinstance(answer, Exception):
            raise answer
        return answer
