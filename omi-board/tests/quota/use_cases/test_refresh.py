"""omi_board.quota.use_cases.refresh: read an account's quota from its provider now."""
import dataclasses
import io
import json
import sqlite3
import tempfile
import unittest
import urllib.error
from pathlib import Path

from fake_http import MESSAGES_HEADERS, FakeHttp, _http_error, _Response
from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports, settings_ports
from omi_board.settings.use_cases.show import show
from omi_board.quota.adapters.claude_subscription_api import MESSAGES_URL, USAGE_URL
from omi_board.quota.use_cases.current import current
from omi_board.quota.use_cases.record import record
from omi_board.quota.use_cases.refresh import refresh
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
NOW = "2026-12-07T10:00:00Z"
FIVE_RESET = "2026-12-07T13:00:00.000Z"    # 1796648400
SECRET = "tok-A-secret-0000"


class Refresh(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.do(add_account_case, "A", "subscription", "t", secret=SECRET, models=["sonnet"])
        self.do(add_account_case, "B", "subscription", "t", secret="tok-B-secret-0000", models=["sonnet"])

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        ports = quota_ports(self.conn) if fn is record else accounts_ports(self.conn) if fn in (add_account_case, edit_account_case, rest_account_case) else self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def samples(self):
        return self.conn.execute("SELECT window, utilization, resets_at, observed_at FROM account_usage_samples"
                                 " ORDER BY id").fetchall()

    def test_refresh_429_stores_retry_then_reads_messages_headers(self):
        # Catches: the usage endpoint hammered despite Retry-After, a wrong messages request, or the headers misread.
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 429, {"Retry-After": "3600"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        result = refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        (url, headers, timeout, _, _), (murl, mheaders, mtimeout, method, body) = http.calls
        self.assertEqual((url, timeout), ("https://api.anthropic.com/api/oauth/usage", 15))
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(headers["Anthropic-beta"], "oauth-2025-04-20")
        row = self.conn.execute("SELECT usage_retry_after FROM accounts WHERE name='A'").fetchone()
        self.assertEqual(row[0], "2026-12-07T11:00:00.000Z")
        self.assertEqual((murl, mtimeout, method), ("https://api.anthropic.com/v1/messages", 30, "POST"))
        self.assertEqual(mheaders["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(mheaders["Anthropic-version"], "2023-06-01")
        self.assertEqual(mheaders["Anthropic-beta"], "oauth-2025-04-20")
        self.assertEqual(json.loads(body), {"model": "claude-haiku-4-5-20251001", "max_tokens": 0,
                                            "messages": [{"role": "user", "content": "ok"}]})
        self.assertEqual(result["source"], "read")
        self.assertEqual(result["limited"], False)
        self.assertEqual(result["usage"]["five_hour"]["utilization"], 0.02)
        self.assertEqual(result["usage"]["five_hour"]["resets_at"], FIVE_RESET)
        self.assertEqual(result["usage"]["seven_day"]["status"], "allowed_warning")
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(len(self.samples()), 2)
        self.assertTrue(all(r.closed for r in http.answers))   # every response and HTTPError closed

        refresh(quota_ports(self.conn, opener=http), "A", "t", "2026-12-07T10:30:00Z")
        self.assertEqual([c[0] for c in http.calls[2:]], [MESSAGES_URL])   # inside the hour: no usage call

    def test_refresh_429_messages_rests_account(self):
        # Catches: a 429 answer treated as an error, so its rejected window never rests the account.
        headers = {**MESSAGES_HEADERS, "anthropic-ratelimit-unified-5h-status": "rejected",
                   "anthropic-ratelimit-unified-5h-utilization": "1.0"}
        http = FakeHttp(usage=lambda: _Response(500, {}),
                        messages=lambda: _http_error(MESSAGES_URL, 429, headers))
        result = refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        self.assertEqual((result["limited"], result["resets_at"]), (True, FIVE_RESET))
        self.assertEqual(show(settings_ports(self.conn), NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertTrue(all(r.closed for r in http.answers))

    def test_refresh_errors(self):
        # Catches: an answer without rate-limit headers or a network failure passing silently.
        http = FakeHttp(usage=lambda: urllib.error.URLError("offline"),
                        messages=lambda: _http_error(MESSAGES_URL, 401, {}))
        with self.assertRaisesRegex(BoardError, r"no rate-limit headers in the probe answer \(HTTP 401\)"):
            refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        http = FakeHttp(usage=lambda: urllib.error.URLError("offline"),
                        messages=lambda: urllib.error.URLError("offline"))
        with self.assertRaisesRegex(BoardError, "offline") as caught:
            refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        self.assertNotIn(SECRET, str(caught.exception))
        self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", secret="k")
        with self.assertRaisesRegex(BoardError, "account 'ds' has no quota read"):
            refresh(quota_ports(self.conn, opener=http), "ds", "t", NOW)

    def test_refresh_stores_read_source(self):
        # Catches: a read sample stored as a run's, so the rail says "from run" for a sample the board paid for.
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 429, {"Retry-After": "3600"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        usage = current(quota_ports(self.conn), "A", NOW)
        self.assertEqual(usage["five_hour"]["source"], "read")
        self.assertEqual(usage["five_hour"]["observed_at"], "2026-12-07T10:00:00.000Z")
        self.do(record, "B", EVENT, "squad", NOW)
        self.assertEqual(current(quota_ports(self.conn), "B", NOW)["seven_day"]["source"], "run")

    def test_refresh_follows_the_quota_source(self):
        # Catches: refresh picking the reader by provider: a subscription with no source still read, or the
        # source's URL not passed to the reader.
        self.do(edit_account_case, "A", "t", quota_source=None)
        with self.assertRaisesRegex(BoardError, "^account 'A' has no quota read$"):
            refresh(quota_ports(self.conn), "A", "t", NOW)
        seen = []

        class Reader:
            def read_quota(self, account, secret, now, url=None):
                seen.append((account, secret, url))
                return "read", []

        class Readers:
            def reader_for(self, source):
                return Reader() if source == "claude-subscription" else None

        from dataclasses import replace
        refresh(replace(quota_ports(self.conn), readers=Readers()), "B", "t", NOW)
        self.assertEqual(seen, [("B", "tok-B-secret-0000", None)])

    def test_balance_only_read(self):
        # Catches: a balance with no `status` resting the account, or a balance-only read leaving the account unseen.
        balance = {"shape": "balance", "amount": 5.0, "unit": "tokens", "limit": None, "money": None,
                   "currency": None, "plan": None, "limits": {"per_minute": None, "concurrent": None},
                   "expires_at": None}

        class Reader:
            def read_quota(self, account, secret, now, url=None):
                return "read", [balance]

        class Readers:
            def reader_for(self, source):
                return Reader()

        from dataclasses import replace
        result = refresh(replace(quota_ports(self.conn), readers=Readers()), "B", "t", NOW)
        self.assertFalse(result["limited"])
        self.assertIsNone(self.conn.execute("SELECT resting_until FROM accounts WHERE name='B'").fetchone()[0])
        shown = current(quota_ports(self.conn), "B", NOW)
        self.assertEqual((shown["balance"]["amount"], shown["observed_at"]), (5.0, "2026-12-07T10:00:00.000Z"))

    def test_refresh_reads_revid_balance(self):
        # Catches: the revid read going to the wrong URL, ignoring quota_url, or leaving last_error behind.
        import json as _json
        seen = []

        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return _json.dumps({"credits": 12.5, "value_vnd": 700, "goi": "basic", "rate_per_minute": 6,
                                    "rate_concurrent": 2, "email": "x@y"}).encode()

        def opener(req, timeout):
            seen.append(req.full_url)
            return Resp()

        self.do(add_account_case, "rv", "api", "t", protocol="anthropic-messages", base_url="https://revidapi.com/v1",
                secret="k", quota_source="revid-account")
        with self.conn:
            self.conn.execute("UPDATE accounts SET last_error='old' WHERE name='rv'")
        refresh(quota_ports(self.conn, opener=opener), "rv", "t", NOW)
        self.do(edit_account_case, "rv", "t", quota_url="https://other.example/acct")
        refresh(quota_ports(self.conn, opener=opener), "rv", "t", NOW)
        self.assertEqual(seen, ["https://revidapi.com/v1/account", "https://other.example/acct"])
        self.assertIsNone(self.conn.execute("SELECT last_error FROM accounts WHERE name='rv'").fetchone()[0])
        self.assertEqual(current(quota_ports(self.conn), "rv", NOW)["balance"]["amount"], 12.5)

    def _revid(self, answer):
        self.do(add_account_case, "rv", "api", "t", protocol="anthropic-messages", base_url="https://revidapi.com/v1",
                secret="k", quota_source="revid-account")
        ports = quota_ports(self.conn)
        ports.readers.reader_for = lambda source: answer
        return ports

    def test_refresh_records_an_unexpected_reader_error(self):
        # Catches: a non-BoardError from the read escaping without last_error.
        class Reader:
            def read_quota(self, *a, **k):
                raise KeyError("x")

        ports = self._revid(Reader())
        with self.assertRaises(BoardError) as caught:
            refresh(ports, "rv", "t", NOW)
        text = "revid-account: unexpected answer (KeyError)"
        self.assertEqual(str(caught.exception), text)
        self.assertEqual(self.conn.execute("SELECT last_error FROM accounts WHERE name='rv'").fetchone()[0], text)

    def test_refresh_records_a_store_error(self):
        # Catches: a store failure (INTEGER overflow) leaving no last_error, or a half-stored sample.
        balance = {"shape": "balance", "amount": 1.0, "unit": "credits", "limit": None, "money": None,
                   "currency": None, "plan": None, "limits": {"per_minute": 2**70, "concurrent": None},
                   "expires_at": None}

        class Reader:
            def read_quota(self, *a, **k):
                return "endpoint", [balance]

        ports = self._revid(Reader())
        with self.assertRaises(BoardError) as caught:
            refresh(ports, "rv", "t", NOW)
        text = "revid-account: unexpected answer (OverflowError)"
        self.assertEqual(str(caught.exception), text)
        self.assertEqual(self.conn.execute("SELECT last_error FROM accounts WHERE name='rv'").fetchone()[0], text)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM account_balance_samples").fetchone()[0], 0)

    def test_refresh_reads_huyide_balance(self):
        # Catches: the HuyIDE sample failing to store, or the read not posting to the fixed URL.
        import json as _json
        seen = []

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return _json.dumps({"ok": True, "isValid": True, "status": "active", "planTier": "api_token",
                                    "expiresAt": "2027-01-09T00:05:29.622Z", "name": "n",
                                    "quota": {"tokenLimit": 100000000, "tokensRemaining": 58675905,
                                              "bonusTokens": 0, "hourlyQuota": None, "weeklyQuota": None},
                                    "recent_requests": [{}]}).encode()

        def opener(req, timeout):
            seen.append((req.full_url, req.get_method()))
            return Resp()

        self.do(add_account_case, "hy", "api", "t", protocol="anthropic-messages",
                base_url="https://gateway.huyide.pro", secret="k", quota_source="huyide-key-usage")
        refresh(quota_ports(self.conn, opener=opener), "hy", "t", NOW)
        self.assertEqual(seen, [("https://www.huyide.pro/api/key-usage", "POST")])
        self.assertEqual(current(quota_ports(self.conn), "hy", NOW)["balance"]["amount"], 58675905)

    def test_refresh_rests_a_go_account_until_its_monthly_reset(self):
        # Catches: a monthly limit resting the account an hour, or the monthly sample not stored.
        reset = "2027-01-01T00:00:00.000Z"
        ok = {"status": "ok", "percent": 10, "resetsAt": "2026-12-07T13:00:00.000Z"}
        answer = {"usage": {"rolling": ok, "weekly": ok,
                            "monthly": {"status": "rate-limited", "percent": 100, "resetsAt": reset}}}
        self.do(add_account_case, "go", "api", "t", protocol="openai-chat",
                base_url="https://opencode.ai/inference/go/openai/v1", secret="k", quota_source="opencode-go")
        result = refresh(quota_ports(self.conn, opener=lambda req, timeout: io.BytesIO(json.dumps(answer).encode())),
                         "go", "t", NOW)
        self.assertEqual((result["limited"], result["resets_at"]), (True, reset))
        self.assertEqual((result["usage"]["monthly"]["utilization"], result["usage"]["monthly"]["status"]),
                         (1.0, "rejected"))
        row = self.conn.execute("SELECT resting_until, last_error FROM accounts WHERE name='go'").fetchone()
        self.assertEqual(tuple(row), (reset, "usage limit: monthly rejected"))

    def test_refresh_401_sets_last_error(self):
        # Catches: a revoked token failing silently, so the rail never shows why the quota went stale.
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 401, {}),
                        messages=lambda: _http_error(MESSAGES_URL, 401, {}))
        with self.assertRaises(BoardError):
            refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        row = self.conn.execute("SELECT last_error, resting_until FROM accounts WHERE name='A'").fetchone()
        self.assertIn("HTTP 401", row["last_error"])
        self.assertIsNone(row["resting_until"])
        self.assertFalse(self.conn.in_transaction)
        # The next good read clears the read's error.
        http = FakeHttp(usage=lambda: _Response(500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        self.assertIsNone(self.conn.execute("SELECT last_error FROM accounts WHERE name='A'").fetchone()[0])

    def test_refresh_failure_keeps_rest_reason(self):
        # Catches: a failed ⟳ on a resting account overwriting why it rests (the usage limit) with the read's error.
        self.do(rest_account_case, "A", "2026-12-07T12:00:00Z", "usage limit: five_hour rejected", "t")
        http = FakeHttp(usage=lambda: _http_error(USAGE_URL, 401, {}),
                        messages=lambda: _http_error(MESSAGES_URL, 401, {}))
        with self.assertRaisesRegex(BoardError, "HTTP 401"):
            refresh(quota_ports(self.conn, opener=http), "A", "t", NOW)
        row = self.conn.execute("SELECT last_error, resting_until FROM accounts WHERE name='A'").fetchone()
        self.assertEqual(tuple(row), ("usage limit: five_hour rejected", "2026-12-07T12:00:00.000Z"))
        self.assertFalse(self.conn.in_transaction)

    def _failing_ports(self, read=None, store=None):
        ports = quota_ports(self.conn, opener=FakeHttp(usage=lambda: _Response(200, MESSAGES_HEADERS),
                                                       messages=lambda: _Response(200, MESSAGES_HEADERS)))
        if read is not None:
            class Reader:
                def read_quota(self, *a, **k):
                    raise read
            ports = dataclasses.replace(ports, readers=type("R", (), {"reader_for": lambda s, src: Reader()})())
        if store is not None:
            inner = ports.quota

            class Quota:
                board_errors = inner.board_errors
                transaction = inner.transaction
                set_last_error = inner.set_last_error

                def store_samples(self, *a, **k):
                    raise store
            ports = dataclasses.replace(ports, quota=Quota())
        return ports

    def _last_error(self):
        return self.conn.execute("SELECT last_error FROM accounts WHERE name='A'").fetchone()[0]

    def test_refresh_board_error_from_read_passes_through(self):
        # Catches: a locked board stored as the account's last_error and reported as a BoardError.
        locked = sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError) as cm:
            refresh(self._failing_ports(read=locked), "A", "t", NOW)
        self.assertIs(cm.exception, locked)
        self.assertIsNone(self._last_error())

    def test_refresh_board_error_from_store_passes_through(self):
        # Catches: a locked board while storing samples recorded as a quota error.
        locked = sqlite3.OperationalError("database is locked")
        with self.assertRaises(sqlite3.OperationalError) as cm:
            refresh(self._failing_ports(store=locked), "A", "t", NOW)
        self.assertIs(cm.exception, locked)
        self.assertIsNone(self._last_error())

    def test_refresh_other_exception_is_recorded_by_type(self):
        # Catches: the board_errors pass-through swallowing every exception class.
        with self.assertRaisesRegex(BoardError, r"unexpected answer \(ValueError\)"):
            refresh(self._failing_ports(read=ValueError("x")), "A", "t", NOW)
        self.assertIn("unexpected answer (ValueError)", self._last_error())


if __name__ == "__main__":
    unittest.main()
