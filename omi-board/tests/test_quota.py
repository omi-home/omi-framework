"""omi_board.quota: rate_limit_event parsing, usage samples, rests, current windows, threshold pick, refresh and the poller's due list."""
import email.message
import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board import items, quota
from omi_board.harnesses import claudecode
from omi_board.providers import claude_subscription
from omi_board import squad_config as sc
from omi_board.entry.wiring import items_ports, runs_ports
from omi_board.runs.use_cases.record_run import add_run
from omi_board.items.use_cases.add_item import add_item
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
NOW = "2026-12-07T10:00:00Z"
FIVE_RESET = "2026-12-07T13:00:00.000Z"    # 1796648400
SEVEN_RESET = "2026-12-13T05:00:00.000Z"   # 1797138000
SECRET = "tok-A-secret-0000"


def event(five_status="allowed", five=0.2, seven=0.7):
    data = json.loads(EVENT)
    windows = data["rate_limit_info"]["unifiedWindows"]
    windows["five_hour"].update(status=five_status, utilization=five)
    windows["seven_day"]["utilization"] = seven
    return json.dumps(data)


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
        self.routes = {claude_subscription.USAGE_URL: usage, claude_subscription.MESSAGES_URL: messages}
        self.calls, self.answers = [], []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, dict(req.header_items()), timeout, req.get_method(), req.data))
        answer = self.routes[req.full_url]()
        if isinstance(answer, io.IOBase) or isinstance(answer, urllib.error.HTTPError):
            self.answers.append(answer)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Quota(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.do(sc.add_account, "A", "subscription", "t", secret=SECRET, models=["sonnet"])
        self.do(sc.add_account, "B", "subscription", "t", secret="tok-B-secret-0000", models=["sonnet"])

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        ports = runs_ports(self.conn) if fn is add_run else self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def samples(self):
        return self.conn.execute("SELECT window, utilization, resets_at, observed_at FROM account_usage_samples"
                                 " ORDER BY id").fetchall()

    def test_parse_fixture_line(self):
        # Catches: a percent read as a fraction, epoch resets left as numbers, a window dropped.
        self.assertEqual(claudecode.parse_quota_event(EVENT), [
            {"window": "five_hour", "utilization": 0.2, "resets_at": FIVE_RESET, "status": "allowed"},
            {"window": "seven_day", "utilization": 0.7, "resets_at": SEVEN_RESET, "status": "allowed"}])

    def test_parse_top_level_fallback(self):
        # Catches: an event without unifiedWindows ignored, so a hit limit is never seen.
        line = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rate_limited", "resetsAt": 1796648400, "rateLimitType": "five_hour"}})
        self.assertEqual(claudecode.parse_quota_event(line), [
            {"window": "five_hour", "utilization": 1.0, "resets_at": FIVE_RESET, "status": "rate_limited"}])

    def test_parse_garbage_is_empty(self):
        # Catches: the undocumented event's parser raising on anything unexpected.
        for line in ("", "nope", "[1]", "null", '{"type":"result"}', '{"type":"rate_limit_event"}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":3}}}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":'
                     '{"utilization":"x","resetsAt":1e300,"status":"allowed"}}}}'):
            self.assertEqual(claudecode.parse_quota_event(line), [], line)

    def test_record_rate_limited_rests_account(self):
        # Catches: a hit limit recorded but the account left ready, or rested until the wrong window's reset.
        answer = self.do(quota.record, "A", event("rate_limited", five=1.0), "squad", NOW)
        self.assertEqual(answer, {"limited": True, "resets_at": FIVE_RESET})
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertEqual(len(self.samples()), 2)
        self.assertEqual(self.do(quota.record, "B", EVENT, "squad", NOW), {"limited": False, "resets_at": None})
        self.assertIsNone(sc.show(self.conn, NOW)["accounts"][1]["resting_until"])

    def test_record_two_limited_windows_one_without_reset(self):
        # Catches: last_error naming a window whose reset is not the one the account rests until.
        data = json.loads(event("rejected", five=1.0))
        del data["rate_limit_info"]["unifiedWindows"]["five_hour"]["resetsAt"]
        data["rate_limit_info"]["unifiedWindows"]["seven_day"]["status"] = "rejected"
        answer = self.do(quota.record, "A", json.dumps(data), "squad", NOW)
        self.assertEqual(answer, {"limited": True, "resets_at": SEVEN_RESET})
        account = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((account["resting_until"], account["last_error"]),
                         (SEVEN_RESET, "usage limit: seven_day rejected"))

    def test_record_unknown_limited_window_rests_without_sample(self):
        # Catches: a limited window the board does not chart (seven_day_opus) leaving the account ready.
        data = json.loads(EVENT)
        data["rate_limit_info"]["unifiedWindows"]["seven_day_opus"] = {"status": "rejected", "resetsAt": 1796648400}
        self.assertEqual(self.do(quota.record, "A", json.dumps(data), "squad", NOW),
                         {"limited": True, "resets_at": FIVE_RESET})
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertEqual(sorted(r["window"] for r in self.samples()), ["five_hour", "seven_day"])
        top = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "rateLimitType": "seven_day_opus"}})   # no reset: rest one hour
        self.assertEqual(self.do(quota.record, "B", top, "squad", NOW),
                         {"limited": True, "resets_at": "2026-12-07T11:00:00.000Z"})
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][1]["resting_until"], "2026-12-07T11:00:00.000Z")

    def test_record_never_shortens_a_rest(self):
        # Catches: a run's 5h limit overwriting an operator's longer rest.
        self.do(sc.rest_account, "A", "2026-12-08T10:00:00Z", "operator", "web")
        self.do(quota.record, "A", event("rejected", five=1.0), "squad", NOW)
        account = sc.show(self.conn, NOW)["accounts"][0]
        self.assertEqual((account["resting_until"], account["last_error"]), ("2026-12-08T10:00:00.000Z", "operator"))
        self.do(sc.rest_account, "B", "2026-12-07T09:00:00Z", "old", "web")   # already past: replaced
        self.do(quota.record, "B", event("rejected", five=1.0), "squad", NOW)
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][1]["resting_until"], FIVE_RESET)

    def test_record_prunes_old_samples(self):
        # Catches: samples piling up forever.
        self.do(quota.record, "A", EVENT, "squad", "2026-11-28T10:00:00Z")   # 9 days before NOW
        self.do(quota.record, "A", EVENT, "squad", "2026-11-30T10:00:00Z")   # 7 days before NOW
        self.do(quota.record, "A", EVENT, "squad", NOW)
        self.assertEqual(sorted({r["observed_at"][:10] for r in self.samples()}), ["2026-11-30", "2026-12-07"])

    def test_current_ignores_passed_reset(self):
        # Catches: a window that already reset still shown (or used for the threshold) as current.
        self.do(quota.record, "A", EVENT, "squad", NOW)
        cur = quota.current(self.conn, "A", "2026-12-07T14:00:00Z")   # after the 5h reset
        self.assertIsNone(cur["five_hour"])
        self.assertEqual(cur["seven_day"]["utilization"], 0.7)
        self.assertEqual(cur["observed_at"], "2026-12-07T10:00:00.000Z")
        self.assertEqual(quota.current(self.conn, "B", NOW)["five_hour"], None)

    def test_current_source_is_newest_sample(self):
        # Catches: the source taken from the live window's sample, so a read newer than the run still says "run".
        self.do(quota.record, "A", EVENT, "squad", NOW)
        self.do(quota._store, "A", [{"window": "five_hour", "utilization": 0.5, "resets_at": None, "status": "allowed"}],
                "t", "2026-12-07T10:05:00.000Z", "read")
        cur = quota.current(self.conn, "A", "2026-12-07T10:06:00Z")
        self.assertEqual(cur["five_hour"]["source"], "run")
        self.assertEqual(cur["source"], "read")
        self.assertEqual(cur["observed_at"], "2026-12-07T10:05:00.000Z")

    def test_current_squad_sums_only_this_account_in_window(self):
        # Catches: other accounts' runs, or runs before the window started, counted as this window's usage.
        self.do(quota.record, "A", EVENT, "squad", NOW)
        key = self.do(lambda conn, *args: add_item(items_ports(conn), *args), "OMI", "chore", "x")
        runs = [("A", "2026-12-07T09:00:00.000Z", 100, 0.5),    # inside 5h (since 08:00) and 7d
                ("A", "2026-12-07T07:00:00.000Z", 10, 0.25),    # inside 7d only
                ("A", "2026-11-30T00:00:00.000Z", 1, 1.0),      # before the 7d window (since 12-06 05:00)
                ("B", "2026-12-07T09:30:00.000Z", 1000, 9.0)]   # another account
        for account, at, tokens, cost in runs:
            run_id = self.do(add_run, key, account=account, input_tokens=tokens, output_tokens=tokens,
                             cache_read_tokens=0, cache_creation_tokens=0, cost_usd=cost)
            self.conn.execute("UPDATE agent_runs SET created_at=? WHERE id=?", (at, run_id))
        squad = quota.current(self.conn, "A", NOW)["squad"]
        self.assertEqual(squad, {"five_hour": {"tokens": 200, "cost": 0.5},
                                 "seven_day": {"tokens": 220, "cost": 0.75}})

    def test_show_fills_usage(self):
        self.do(quota.record, "A", EVENT, "squad", NOW)
        usage = sc.show(self.conn, NOW)["accounts"][0]["usage"]
        self.assertEqual(usage["five_hour"]["utilization"], 0.2)
        self.assertEqual(usage["seven_day"]["resets_at"], SEVEN_RESET)

    def test_refresh_429_stores_retry_then_reads_messages_headers(self):
        # Catches: the usage endpoint hammered despite Retry-After, a wrong messages request, or the headers misread.
        http = FakeHttp(usage=lambda: _http_error(claude_subscription.USAGE_URL, 429, {"Retry-After": "3600"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        result = quota.refresh(self.conn, "A", "t", NOW, opener=http)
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

        quota.refresh(self.conn, "A", "t", "2026-12-07T10:30:00Z", opener=http)
        self.assertEqual([c[0] for c in http.calls[2:]], [claude_subscription.MESSAGES_URL])   # inside the hour: no usage call

    def test_refresh_429_messages_rests_account(self):
        # Catches: a 429 answer treated as an error, so its rejected window never rests the account.
        headers = {**MESSAGES_HEADERS, "anthropic-ratelimit-unified-5h-status": "rejected",
                   "anthropic-ratelimit-unified-5h-utilization": "1.0"}
        http = FakeHttp(usage=lambda: _Response(500, {}),
                        messages=lambda: _http_error(claude_subscription.MESSAGES_URL, 429, headers))
        result = quota.refresh(self.conn, "A", "t", NOW, opener=http)
        self.assertEqual((result["limited"], result["resets_at"]), (True, FIVE_RESET))
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertTrue(all(r.closed for r in http.answers))

    def test_refresh_errors(self):
        # Catches: an answer without rate-limit headers or a network failure passing silently.
        http = FakeHttp(usage=lambda: urllib.error.URLError("offline"),
                        messages=lambda: _http_error(claude_subscription.MESSAGES_URL, 401, {}))
        with self.assertRaisesRegex(BoardError, r"no rate-limit headers in the probe answer \(HTTP 401\)"):
            quota.refresh(self.conn, "A", "t", NOW, opener=http)
        http = FakeHttp(usage=lambda: urllib.error.URLError("offline"),
                        messages=lambda: urllib.error.URLError("offline"))
        with self.assertRaisesRegex(BoardError, "offline") as caught:
            quota.refresh(self.conn, "A", "t", NOW, opener=http)
        self.assertNotIn(SECRET, str(caught.exception))
        self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", secret="k")
        with self.assertRaisesRegex(BoardError, "account 'ds' has no quota read"):
            quota.refresh(self.conn, "ds", "t", NOW, opener=http)

    def test_refresh_stores_read_source(self):
        # Catches: a read sample stored as a run's, so the rail says "from run" for a sample the board paid for.
        http = FakeHttp(usage=lambda: _http_error(claude_subscription.USAGE_URL, 429, {"Retry-After": "3600"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        quota.refresh(self.conn, "A", "t", NOW, opener=http)
        usage = quota.current(self.conn, "A", NOW)
        self.assertEqual(usage["five_hour"]["source"], "read")
        self.assertEqual(usage["five_hour"]["observed_at"], "2026-12-07T10:00:00.000Z")
        self.do(quota.record, "B", EVENT, "squad", NOW)
        self.assertEqual(quota.current(self.conn, "B", NOW)["seven_day"]["source"], "run")

    def test_refresh_401_sets_last_error(self):
        # Catches: a revoked token failing silently, so the rail never shows why the quota went stale.
        http = FakeHttp(usage=lambda: _http_error(claude_subscription.USAGE_URL, 401, {}),
                        messages=lambda: _http_error(claude_subscription.MESSAGES_URL, 401, {}))
        with self.assertRaises(BoardError):
            quota.refresh(self.conn, "A", "t", NOW, opener=http)
        row = self.conn.execute("SELECT last_error, resting_until FROM accounts WHERE name='A'").fetchone()
        self.assertIn("HTTP 401", row["last_error"])
        self.assertIsNone(row["resting_until"])
        self.assertFalse(self.conn.in_transaction)
        # The next good read clears the read's error.
        http = FakeHttp(usage=lambda: _Response(500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        quota.refresh(self.conn, "A", "t", NOW, opener=http)
        self.assertIsNone(self.conn.execute("SELECT last_error FROM accounts WHERE name='A'").fetchone()[0])

    def test_refresh_failure_keeps_rest_reason(self):
        # Catches: a failed ⟳ on a resting account overwriting why it rests (the usage limit) with the read's error.
        self.do(sc.rest_account, "A", "2026-12-07T12:00:00Z", "usage limit: five_hour rejected", "t")
        http = FakeHttp(usage=lambda: _http_error(claude_subscription.USAGE_URL, 401, {}),
                        messages=lambda: _http_error(claude_subscription.MESSAGES_URL, 401, {}))
        with self.assertRaisesRegex(BoardError, "HTTP 401"):
            quota.refresh(self.conn, "A", "t", NOW, opener=http)
        row = self.conn.execute("SELECT last_error, resting_until FROM accounts WHERE name='A'").fetchone()
        self.assertEqual(tuple(row), ("usage limit: five_hour rejected", "2026-12-07T12:00:00.000Z"))
        self.assertFalse(self.conn.in_transaction)

    def test_due_respects_interval_rest_and_off(self):
        # Catches: the poller reading a fresh, resting or disabled account, retrying a failed one every tick,
        # or reading at all once the interval is 0.
        for name in ("C", "D"):
            self.do(sc.add_account, name, "subscription", "t", secret=f"tok-{name}-secret-0000")
        self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", secret="k")
        self.do(quota.record, "A", EVENT, "squad", "2026-12-07T09:49:00Z")   # 11 min old
        self.do(quota.record, "B", EVENT, "squad", "2026-12-07T09:55:00Z")   # 5 min old
        self.do(sc.rest_account, "C", "2026-12-07T12:00:00Z", "usage limit", "t")
        self.do(sc.edit_account, "D", "t", enabled=False)
        self.assertEqual(quota.due(self.conn, NOW, {}), ["A"])
        self.assertEqual(quota.due(self.conn, NOW, {"A": "2026-12-07T09:58:00.000Z"}), [])
        self.assertEqual(quota.due(self.conn, NOW, {"A": "2026-12-07T09:49:00.000Z"}), ["A"])
        self.do(sc.set_setting, "quota_refresh_minutes", 0, "t")
        self.assertEqual(quota.due(self.conn, NOW, {}), [])


class QuotaCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        for name in ("A", "B"):
            with mock.patch("sys.stdin", io.StringIO(f"tok-{name}\n")):
                run_cli_json(self.root, "squad-config", "account", "add", name, "--kind", "subscription",
                             "--secret", "-")
            run_cli_json(self.root, "squad-config", "account", "models", name, "--add", "sonnet", "--add", "opus", "--add", "haiku")
            run_cli_json(self.root, "squad-config", "account", "edit", name, "--enable")
        for p in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")

    def tearDown(self):
        self._tmp.cleanup()

    def test_usage_from_stdin_and_threshold_pick(self):
        # Catches: pick ignoring recorded usage, so a near-limit subscription keeps getting runs.
        data = json.loads(event(five=0.95))   # the CLI uses the real clock: resets one hour / one day from now
        for window, seconds in (("five_hour", 3600), ("seven_day", 86400)):
            data["rate_limit_info"]["unifiedWindows"][window]["resetsAt"] = int(time.time()) + seconds
        lines = json.dumps(data) + '\n{"type":"result"}\n'
        with mock.patch("sys.stdin", io.StringIO(lines)):
            answer = run_cli_json(self.root, "squad-config", "account", "usage", "A", "--event", "-")
        self.assertEqual(answer, {"limited": False, "resets_at": None})
        self.assertEqual(run_cli_json(self.root, "squad-config", "pick", "engineer")["account"], "B")
        code, _, err = run_cli(self.root, "squad-config", "account", "usage", "A", "--event", "x")
        self.assertEqual(code, 1)
        self.assertIn("--event", err)

    def test_refresh_command(self):
        http = FakeHttp(usage=lambda: _http_error(claude_subscription.USAGE_URL, 429, {"Retry-After": "60"}),
                        messages=lambda: _Response(200, MESSAGES_HEADERS))
        with mock.patch("urllib.request.urlopen", http):
            data = run_cli_json(self.root, "squad-config", "account", "refresh", "A")
        self.assertEqual(data["source"], "read")
        self.assertIn("five_hour", data["usage"])

if __name__ == "__main__":
    unittest.main()
