"""omi_board.quota.adapters.claude_subscription_api: the usage endpoint and the max_tokens 0 messages read."""
import json
import tempfile
import unittest

from fake_http import MESSAGES_HEADERS, FakeHttp, _http_error, _Response
from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.entry.wiring import accounts_ports
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.quota.adapters.claude_subscription_api import MESSAGES_URL, USAGE_URL, ClaudeSubscriptionApi
from omi_board.quota.adapters.sqlite_quota import SqliteQuota
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

NOW = "2026-12-07T10:00:00.000Z"
SECRET = "tok-A-secret-0000"


class ClaudeSubscriptionApiTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "A", "subscription", "t", secret=SECRET)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def retry_after(self):
        return self.conn.execute("SELECT usage_retry_after FROM accounts WHERE name='A'").fetchone()[0]

    def test_requests_carry_todays_headers(self):
        # Catches: a moved request losing the bearer token, the oauth beta flag or the API version.
        http = FakeHttp(usage=lambda: _Response(500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        source, samples = ClaudeSubscriptionApi(SqliteQuota(self.conn), http).read_quota("A", SECRET, NOW)
        self.assertEqual((source, len(samples)), ("read", 2))
        (url, headers, timeout, method, _), (murl, mheaders, mtimeout, mmethod, body) = http.calls
        self.assertEqual((url, timeout, method), (USAGE_URL, 15, "GET"))
        self.assertEqual(headers, {"Authorization": f"Bearer {SECRET}", "Anthropic-beta": "oauth-2025-04-20"})
        self.assertEqual((murl, mtimeout, mmethod), (MESSAGES_URL, 30, "POST"))
        self.assertEqual(mheaders, {"Authorization": f"Bearer {SECRET}", "Anthropic-version": "2023-06-01",
                                    "Anthropic-beta": "oauth-2025-04-20", "Content-type": "application/json"})
        self.assertEqual(json.loads(body)["max_tokens"], 0)

    def test_url_is_ignored(self):
        # Catches: a quota_url sending a subscription's token anywhere but Anthropic's fixed URLs.
        http = FakeHttp(usage=lambda: _Response(500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        ClaudeSubscriptionApi(SqliteQuota(self.conn), http).read_quota("A", SECRET, NOW, url="https://evil.example/x")
        self.assertEqual([c[0] for c in http.calls], [USAGE_URL, MESSAGES_URL])

    def test_429_without_retry_after_waits_an_hour(self):
        # Catches: a 429 without Retry-After asking the usage endpoint again on the next read.
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 429, {}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        ClaudeSubscriptionApi(SqliteQuota(self.conn), http).read_quota("A", SECRET, NOW)
        self.assertEqual(self.retry_after(), "2026-12-07T11:00:00.000Z")
        self.assertFalse(self.conn.in_transaction)

    def test_no_headers_is_an_error_without_the_secret(self):
        http = FakeHttp(usage=lambda: _Response(500, {}), messages=lambda: _Response(200, {}))
        with self.assertRaisesRegex(BoardError, r"no rate-limit headers in the probe answer \(HTTP 200\)") as caught:
            ClaudeSubscriptionApi(SqliteQuota(self.conn), http).read_quota("A", SECRET, NOW)
        self.assertNotIn(SECRET, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
