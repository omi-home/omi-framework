"""omi_board.settings.use_cases.show: the whole squad configuration, never a secret."""
from datetime import datetime
import json
import tempfile
import unittest
from pathlib import Path

from helpers import make_root

from omi_board.accounts.use_cases.add_account import add_account
from omi_board.accounts.use_cases.edit_account import edit_account
from omi_board.accounts.use_cases.secret_of import secret_of
from omi_board.entry.wiring import accounts_ports, profiles_ports, quota_ports, settings_ports
from omi_board.profiles.domain.defaults import DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE
from omi_board.profiles.use_cases.edit_profile import edit_profile
from omi_board.quota.use_cases.record import record
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.stamps import stamp

NOW = "2026-12-07T10:00:00Z"
SECRET = "sk-abc12345"
RATE_LIMIT_EVENT = (Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl").read_text(
    encoding="utf-8").splitlines()[1]


class Show(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        self.p = settings_ports(self.conn)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, ports_fn, *args, **kwargs):
        with transaction(self.conn):
            return fn(ports_fn(self.conn), *args, **kwargs)

    def test_fresh_show_is_defaults(self):
        # Catches: a fresh board (no stored profiles) listing only DEFAULT_PROFILES, so the
        # quality-control-engineer profile shows up only after the first unrelated profile write.
        shown = show(self.p, NOW)
        from omi_board.settings.domain.settings_rules import DEFAULTS
        self.assertEqual(shown["settings"], DEFAULTS)
        self.assertEqual(sorted(shown["profiles"], key=lambda p: p["name"]),
                         sorted([{**p, "off_until": None} for p in [*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE]],
                               key=lambda p: p["name"]))
        self.assertEqual(shown["accounts"], [])
        self.assertEqual(shown["history"], [])
        self.assertEqual([(p["name"], p["model"], p["effort"], p["level"], p["position"]) for p in shown["profiles"]],
                         [("engineer-deep", "opus", "high", "high", 1), ("reviewer", "opus", "high", "high", 1),
                          ("quality-control-engineer", "opus", "high", "high", 1),
                          ("engineer", "sonnet", "medium", "medium", 1),
                          ("reviewer-medium", "sonnet", "medium", "medium", 1),
                          ("engineer-low", "sonnet", "low", "low", 1)])

    def test_show_reports_off_until(self):
        # Catches: off_until missing in show (and so in show --json and /api/settings), or present outside the hours.
        hours = "mon-fri 08:00-11:00,13:00-17:00"
        self.do(edit_profile, profiles_ports, "engineer", "t", off_hours=hours)
        local = lambda hour: datetime(2027, 1, 4, hour, 0).astimezone()
        by = lambda now: {p["name"]: p for p in show(self.p, stamp(local(now)))["profiles"]}
        self.assertEqual(by(9)["engineer"]["off_until"], stamp(local(11)))
        self.assertIsNone(by(12)["engineer"]["off_until"])
        self.assertIsNone(by(9)["reviewer"]["off_until"])
        self.do(edit_profile, profiles_ports, "engineer", "t", enabled=False)
        self.assertEqual(by(9)["engineer"]["off_until"], stamp(local(11)))

    def test_show_lists_the_quota_sources(self):
        sources = show(self.p, NOW)["quota_sources"]
        self.assertEqual(sources[0], {"id": "claude-subscription", "label": "Claude Pro / Max usage",
                                      "shape": "windows", "kind": "subscription",
                                      "read_cost": "~8 input tokens per read", "suggest_hosts": [],
                                      "default_url": None})
        json.dumps(sources)

    def _api(self, name="HuyIDE-v2", **kw):
        self.do(add_account, accounts_ports, name, "api", "t", protocol="anthropic-messages",
                base_url="https://gateway.huyide.pro/v1", secret="sk-secret-0000", models=["m"], **kw)
        return show(self.p, NOW)["accounts"][0]

    def test_api_account_without_source_gets_suggestion(self):
        # Catches: an api account on a known host with no quota source going unflagged.
        self.assertEqual(self._api()["suggested_source"], "huyide-key-usage")

    def test_no_suggestion_with_source_disabled_or_subscription(self):
        self.assertIsNone(self._api(quota_source="huyide-key-usage")["suggested_source"])
        self.do(edit_account, accounts_ports, "HuyIDE-v2", "t", quota_source=None, enabled=False)
        self.assertIsNone(show(self.p, NOW)["accounts"][0]["suggested_source"])
        self.do(add_account, accounts_ports, "A", "subscription", "t", secret="tok-A-secret-0000", models=["sonnet"])
        self.assertIsNone([a for a in show(self.p, NOW)["accounts"] if a["name"] == "A"][0]["suggested_source"])

    def test_show_fills_usage(self):
        self.do(add_account, accounts_ports, "A", "subscription", "t", secret="tok-A-secret-0000", models=["sonnet"])
        self.do(record, quota_ports, "A", RATE_LIMIT_EVENT, "squad", NOW)
        usage = show(self.p, NOW)["accounts"][0]["usage"]
        self.assertEqual(usage["five_hour"]["utilization"], 0.2)
        self.assertEqual(usage["seven_day"]["resets_at"], "2026-12-13T05:00:00.000Z")

    def test_show_has_harness_registry(self):
        self.do(add_account, accounts_ports, "main", "subscription", "t", secret="tok-main-0000",
                models=["sonnet", "opus", "haiku"])
        self.do(add_account, accounts_ports, "ds", "api", "t", protocol="anthropic-messages", base_url="http://x/anthropic")
        shown = show(self.p, NOW)
        self.assertEqual(shown["harnesses"]["claudecode"]["accounts"], ["api:anthropic-messages", "claude-subscription"])
        by = {a["name"]: a for a in shown["accounts"]}
        self.assertEqual(by["main"]["read_cost"], "~8 input tokens per read")
        self.assertEqual(by["main"]["provider"], "claude-subscription")
        self.assertIsNone(by["ds"]["read_cost"])
        self.assertEqual([s["id"] for s in shown["subscriptions"]],
                         ["claude-subscription", "chatgpt-subscription", "google-ai-pro", "glm-coding-plan",
                          "kimi-subscription"])

    def test_defaults_are_off_and_subscription_gets_no_model(self):
        self.assertTrue(all(not p["enabled"] for p in show(self.p, NOW)["profiles"]
                            if p["role"] != "quality-control-engineer"))
        a = self.do(add_account, accounts_ports, "s", "subscription", "user")
        self.assertEqual(a["models"], [])
        self.do(add_account, accounts_ports, "t", "subscription", "user", models=["claude-sonnet-5-5"])
        self.assertTrue(all(not p["enabled"] for p in show(self.p, NOW)["profiles"]
                            if p["role"] != "quality-control-engineer"))

    def test_secret_never_in_show_or_history(self):
        account = self.do(add_account, accounts_ports, "A", "subscription", "t", secret=SECRET,
                          models=["sonnet", "opus", "haiku"])
        self.do(edit_account, accounts_ports, "A", "t", secret="sk-xyz98765")
        blob = json.dumps([account, show(self.p, NOW)])
        events = json.dumps([tuple(r) for r in self.conn.execute("SELECT * FROM settings_events")])
        for text in (blob, events):
            self.assertNotIn(SECRET, text)
            self.assertNotIn("sk-xyz98765", text)
        shown = show(self.p, NOW)["accounts"][0]
        self.assertEqual((shown["secret_hint"], shown["has_secret"]), ("...8765", True))
        self.assertEqual(shown["models"], ["sonnet", "opus", "haiku"])
        self.assertEqual(shown["priority"], 1)
        self.assertIn(("secret", None, "changed"),
                      [(h["field"], h["old"], h["new"]) for h in show(self.p, NOW)["history"]])
        self.assertEqual(self.do(secret_of, accounts_ports, "A"), "sk-xyz98765")


if __name__ == "__main__":
    unittest.main()
