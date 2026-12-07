"""omi_board.quota: rate_limit_event parsing, usage samples, rests, current windows, threshold pick and probe."""
import email.message
import io
import json
import subprocess
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board import agent_runs, items, quota
from omi_board import squad_config as sc
from omi_board.store import BoardError, open_board, transaction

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


class _Http429(urllib.error.HTTPError):
    def __init__(self, retry_after):
        headers = email.message.Message()
        headers["Retry-After"] = retry_after
        super().__init__(quota.USAGE_URL, 429, "Too Many Requests", headers, io.BytesIO(b"{}"))


class Quota(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.do(sc.add_account, "A", "subscription", "t", secret=SECRET)
        self.do(sc.add_account, "B", "subscription", "t", secret="tok-B-secret-0000")

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        with transaction(self.conn):
            return fn(self.conn, *args, **kwargs)

    def samples(self):
        return self.conn.execute("SELECT window, utilization, resets_at, observed_at FROM account_usage_samples"
                                 " ORDER BY id").fetchall()

    def test_parse_fixture_line(self):
        # Catches: a percent read as a fraction, epoch resets left as numbers, a window dropped.
        self.assertEqual(quota.parse_event(EVENT), [
            {"window": "five_hour", "utilization": 0.2, "resets_at": FIVE_RESET, "status": "allowed"},
            {"window": "seven_day", "utilization": 0.7, "resets_at": SEVEN_RESET, "status": "allowed"}])

    def test_parse_top_level_fallback(self):
        # Catches: an event without unifiedWindows ignored, so a hit limit is never seen.
        line = json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rate_limited", "resetsAt": 1796648400, "rateLimitType": "five_hour"}})
        self.assertEqual(quota.parse_event(line), [
            {"window": "five_hour", "utilization": 1.0, "resets_at": FIVE_RESET, "status": "rate_limited"}])

    def test_parse_garbage_is_empty(self):
        # Catches: the undocumented event's parser raising on anything unexpected.
        for line in ("", "nope", "[1]", "null", '{"type":"result"}', '{"type":"rate_limit_event"}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":3}}}',
                     '{"type":"rate_limit_event","rate_limit_info":{"unifiedWindows":{"five_hour":'
                     '{"utilization":"x","resetsAt":1e300,"status":"allowed"}}}}'):
            self.assertEqual(quota.parse_event(line), [], line)

    def test_record_rate_limited_rests_account(self):
        # Catches: a hit limit recorded but the account left ready, or rested until the wrong window's reset.
        answer = self.do(quota.record, "A", event("rate_limited", five=1.0), "squad", NOW)
        self.assertEqual(answer, {"limited": True, "resets_at": FIVE_RESET})
        self.assertEqual(sc.show(self.conn, NOW)["accounts"][0]["resting_until"], FIVE_RESET)
        self.assertEqual(len(self.samples()), 2)
        self.assertEqual(self.do(quota.record, "B", EVENT, "squad", NOW), {"limited": False, "resets_at": None})
        self.assertIsNone(sc.show(self.conn, NOW)["accounts"][1]["resting_until"])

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

    def test_current_squad_sums_only_this_account_in_window(self):
        # Catches: other accounts' runs, or runs before the window started, counted as this window's usage.
        self.do(quota.record, "A", EVENT, "squad", NOW)
        key = self.do(items.add_item, "OMI", "chore", "x")
        runs = [("A", "2026-12-07T09:00:00.000Z", 100, 0.5),    # inside 5h (since 08:00) and 7d
                ("A", "2026-12-07T07:00:00.000Z", 10, 0.25),    # inside 7d only
                ("A", "2026-11-30T00:00:00.000Z", 1, 1.0),      # before the 7d window (since 12-06 05:00)
                ("B", "2026-12-07T09:30:00.000Z", 1000, 9.0)]   # another account
        for account, at, tokens, cost in runs:
            run_id = self.do(agent_runs.add_run, key, account=account, input_tokens=tokens, output_tokens=tokens,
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

    def test_probe_429_stores_retry_then_runs_haiku(self):
        # Catches: the usage endpoint hammered despite Retry-After, or the secret passed on argv.
        calls, runs = [], []

        def opener(req, timeout):
            calls.append((req.full_url, dict(req.header_items()), timeout))
            raise _Http429("3600")

        def runner(argv, **kwargs):
            runs.append((argv, kwargs))
            return subprocess.CompletedProcess(argv, 0, FIXTURE.read_text(encoding="utf-8"), "")

        result = quota.probe(self.conn, self.root, "A", "t", NOW, runner=runner, opener=opener)
        self.assertEqual(len(calls), 1)
        url, headers, timeout = calls[0]
        self.assertEqual((url, timeout), ("https://api.anthropic.com/api/oauth/usage", 15))
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(headers["Anthropic-beta"], "oauth-2025-04-20")
        row = self.conn.execute("SELECT usage_retry_after FROM accounts WHERE name='A'").fetchone()
        self.assertEqual(row[0], "2026-12-07T11:00:00.000Z")
        argv, kwargs = runs[0]
        self.assertEqual(argv[1:], ["-p", "ok", "--model", "haiku", "--output-format", "stream-json", "--verbose"])
        self.assertNotIn(SECRET, " ".join(argv))
        self.assertEqual(kwargs["env"]["CLAUDE_CODE_OAUTH_TOKEN"], SECRET)
        self.assertEqual(kwargs["timeout"], 90)
        self.assertFalse(Path(kwargs["cwd"]).exists())   # a fresh temp dir, removed after the run
        self.assertEqual(result["source"], "haiku")
        self.assertEqual(result["usage"]["five_hour"]["utilization"], 0.2)
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(len(self.samples()), 2)

        quota.probe(self.conn, self.root, "A", "t", "2026-12-07T10:30:00Z", runner=runner, opener=opener)
        self.assertEqual(len(calls), 1)   # inside the hour: no second HTTP call
        self.assertEqual(len(runs), 2)

    def test_probe_errors(self):
        def opener(req, timeout):
            raise urllib.error.URLError("offline")

        def missing(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        with self.assertRaisesRegex(BoardError, "claude CLI not found on PATH"):
            quota.probe(self.conn, self.root, "A", "t", NOW, runner=missing, opener=opener)
        quiet = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, '{"type":"result"}\n', "")
        with self.assertRaisesRegex(BoardError, "no rate_limit_event"):
            quota.probe(self.conn, self.root, "A", "t", NOW, runner=quiet, opener=opener)
        self.do(sc.add_account, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", secret="k")
        with self.assertRaisesRegex(BoardError, "subscription"):
            quota.probe(self.conn, self.root, "ds", "t", NOW, runner=quiet, opener=opener)


class QuotaCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        for name in ("A", "B"):
            with mock.patch("sys.stdin", io.StringIO(f"tok-{name}\n")):
                run_cli_json(self.root, "squad-config", "account", "add", name, "--kind", "subscription",
                             "--secret", "-")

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

    def test_probe_command(self):
        runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, FIXTURE.read_text(encoding="utf-8"), "")
        opener = mock.Mock(side_effect=_Http429("60"))
        with mock.patch.object(quota.subprocess, "run", runner), \
                mock.patch.object(quota.urllib.request, "urlopen", opener):
            data = run_cli_json(self.root, "squad-config", "account", "probe", "A")
        self.assertEqual(data["source"], "haiku")
        self.assertIn("five_hour", data["usage"])


if __name__ == "__main__":
    unittest.main()
