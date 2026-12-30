"""omi_board.shared.domain.quota_sources: the registry of quota sources and the URL a read goes to."""
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from omi_board.quota.adapters.readers import SOURCES
from omi_board.quota.domain.claude_usage import READ_COST
from omi_board.shared.domain import quota_sources
from omi_board.shared.domain.errors import BoardError

_BALANCE = {"label": "x balance", "shape": "balance", "kind": "api", "read_cost": "free", "suggest_hosts": (),
            "default_url": "{base_url}/account"}


class QuotaSources(unittest.TestCase):
    def test_claude_subscription_entry(self):
        self.assertEqual(list(quota_sources.QUOTA_SOURCES)[0], "claude-subscription")
        self.assertEqual(quota_sources.QUOTA_SOURCES["claude-subscription"],
                         {"label": "Claude Pro / Max usage", "shape": "windows", "kind": "subscription",
                          "read_cost": "~8 input tokens per read", "suggest_hosts": (), "default_url": None})

    def test_huyide_key_usage_entry(self):
        self.assertEqual(quota_sources.QUOTA_SOURCES["huyide-key-usage"],
                         {"label": "HuyIDE key usage", "shape": "balance", "kind": "api", "read_cost": "free",
                          "suggest_hosts": ("gateway.huyide.pro",),
                          "default_url": "https://www.huyide.pro/api/key-usage"})
        self.assertEqual(quota_sources.read_url("huyide-key-usage", "https://gateway.huyide.pro/v1", None),
                         "https://www.huyide.pro/api/key-usage")

    def test_opencode_go_entry(self):
        self.assertEqual(quota_sources.QUOTA_SOURCES["opencode-go"],
                         {"label": "OpenCode Go usage", "shape": "windows", "kind": "api", "read_cost": "free",
                          "suggest_hosts": ("opencode.ai",),
                          "default_url": "https://opencode.ai/inference/go/v1/usage"})
        base = "https://opencode.ai/inference/go/openai/v1"
        self.assertEqual(quota_sources.read_url("opencode-go", base, None), "https://opencode.ai/inference/go/v1/usage")
        self.assertEqual(quota_sources.suggest_source(base), "opencode-go")
        self.assertIsNone(quota_sources.suggest_source("https://opencode.ai.example.com/inference/go/openai/v1"))

    def test_revid_account_entry(self):
        self.assertEqual(quota_sources.QUOTA_SOURCES["revid-account"],
                         {"label": "revid account balance", "shape": "balance", "kind": "api", "read_cost": "free",
                          "suggest_hosts": ("revidapi.com",), "default_url": "{base_url}/account"})
        self.assertEqual(quota_sources.read_url("revid-account", "https://revidapi.com/v1", None),
                         "https://revidapi.com/v1/account")

    def test_read_cost_pinned_to_the_claude_parser(self):
        self.assertEqual(quota_sources.QUOTA_SOURCES["claude-subscription"]["read_cost"], READ_COST)

    def test_readers_match_the_registry(self):
        self.assertEqual(list(SOURCES), list(quota_sources.QUOTA_SOURCES))

    def test_source_info(self):
        self.assertEqual(quota_sources.source_info("claude-subscription")["kind"], "subscription")
        with self.assertRaisesRegex(BoardError, "unknown quota source 'nope'"):
            quota_sources.source_info("nope")

    def test_read_url_fills_base_url_without_trailing_slash(self):
        with mock.patch.dict(quota_sources.QUOTA_SOURCES, {"x-account": _BALANCE}):
            self.assertEqual(quota_sources.read_url("x-account", "https://revidapi.com/v1/", None),
                             "https://revidapi.com/v1/account")

    def test_read_url_quota_url_wins(self):
        with mock.patch.dict(quota_sources.QUOTA_SOURCES, {"x-account": _BALANCE}):
            self.assertEqual(quota_sources.read_url("x-account", "https://revidapi.com/v1", "https://other.example/a"),
                             "https://other.example/a")

    def test_read_url_none_without_default(self):
        self.assertIsNone(quota_sources.read_url("claude-subscription", None, None))

    def test_suggest_source_by_host(self):
        self.assertEqual(quota_sources.suggest_source("https://gateway.huyide.pro/v1"), "huyide-key-usage")
        self.assertEqual(quota_sources.suggest_source("https://revidapi.com/v1"), "revid-account")
        self.assertIsNone(quota_sources.suggest_source("https://api.revidapi.com"))

    def test_suggest_source_none_without_a_host(self):
        self.assertEqual(quota_sources.suggest_source("https://User@Gateway.Huyide.pro:8443/v1?x=1"), "huyide-key-usage")
        self.assertIsNone(quota_sources.suggest_source(None))
        self.assertIsNone(quota_sources.suggest_source("not a url"))

    def test_imports_nothing_from_quota(self):
        code = ("import sys, omi_board.shared.domain.quota_sources; "
                "sys.exit(any(m.startswith('omi_board.quota') for m in sys.modules))")
        r = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
