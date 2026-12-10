"""omi_board.providers and harnesses: the registries, subscription types, the Claude read request."""
import json
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, make_root
from test_quota import MESSAGES_HEADERS, NOW, SECRET, FakeHttp, _http_error, _Response
from omi_board import harnesses, providers, quota
from omi_board import squad_config as sc
from omi_board.store import BoardError, open_board, transaction


class Providers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            sc.add_account(self.conn, "sub", "subscription", "t", secret=SECRET)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_provider_of(self):
        self.assertEqual(providers.provider_of({"kind": "subscription", "protocol": None}), "claude-subscription")
        self.assertEqual(providers.provider_of({"kind": "api", "protocol": "openai-chat"}), "api:openai-chat")

    def test_claudecode_compat(self):
        d = harnesses.describe()["claudecode"]
        self.assertEqual(d["accounts"], ["api:anthropic-messages", "claude-subscription"])
        self.assertEqual(d["models"]["claude-subscription"], ["sonnet", "opus", "haiku"])

    def test_subscription_types(self):
        subs = providers.subscriptions()
        self.assertEqual([s["id"] for s in subs], ["claude-subscription", "chatgpt-subscription", "google-ai-pro",
                                                   "glm-coding-plan", "kimi-subscription"])
        self.assertEqual([s["id"] for s in subs if s["supported"]], ["claude-subscription"])
        self.assertEqual(subs[0]["models"], ["sonnet", "opus", "haiku"])
        self.assertTrue(all(s["models"] == [] for s in subs[1:]))
        self.assertTrue(all(s["id"] in providers.PROVIDERS for s in subs if s["supported"]))

    def test_read_sends_max_tokens_zero(self):
        http = FakeHttp(usage=lambda: _http_error("u", 500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        mod = providers.PROVIDERS["claude-subscription"]
        self.assertEqual(mod.READ_COST, "~8 input tokens per read")
        source, samples = mod.read_quota(self.conn, "sub", SECRET, NOW, http)
        self.assertEqual(source, "read")
        self.assertEqual(json.loads(http.calls[-1][4])["max_tokens"], 0)
        self.assertEqual([(s["window"], s["utilization"], s["resets_at"]) for s in samples],
                         [("five_hour", 0.02, "2026-12-07T13:00:00.000Z"),
                          ("seven_day", 0.78, "2026-12-13T05:00:00.000Z")])

    def test_opencode_harness(self):
        h = harnesses.HARNESSES["opencode"]
        self.assertEqual(h.ACCOUNTS, frozenset({"api:openai-chat"}))
        self.assertEqual(h.parse_quota_event('{"type":"step_finish"}'), [])

    def test_record_unknown_harness(self):
        with self.assertRaisesRegex(BoardError, "unknown harness 'codex'"):
            quota.record(self.conn, "sub", "{}", "t", NOW, harness="codex")

    def test_registries_import_alone(self):
        # Catches: an import cycle that works only when squad_config or quota is imported first.
        for mod in ("omi_board.providers", "omi_board.harnesses", "omi_board.providers.claude_subscription",
                    "omi_board.harnesses.claudecode", "omi_board.quota"):
            r = subprocess.run([sys.executable, "-c", f"import {mod}"], cwd=SCRIPTS, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{mod}: {r.stderr[-300:]}")


if __name__ == "__main__":
    unittest.main()
