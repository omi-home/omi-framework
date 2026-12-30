"""omi_board.quota.adapters.readers: the quota reader of each quota source."""
import json
import subprocess
import sys
import tempfile
import unittest

from fake_http import MESSAGES_HEADERS, FakeHttp, _http_error, _Response
from helpers import SCRIPTS, make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.entry.wiring import accounts_ports
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.quota.adapters.readers import SOURCES, Readers
from omi_board.quota.adapters.sqlite_quota import SqliteQuota
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.providers import subscriptions
from omi_board.shared.domain.quota_sources import QUOTA_SOURCES

NOW = "2026-12-07T10:00:00Z"
SECRET = "tok-A-secret-0000"


class ReadersTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "sub", "subscription", "t", secret=SECRET)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_read_sends_max_tokens_zero(self):
        http = FakeHttp(usage=lambda: _http_error("u", 500, {}), messages=lambda: _Response(200, MESSAGES_HEADERS))
        reader = Readers(SqliteQuota(self.conn), http).reader_for("claude-subscription")
        self.assertEqual(reader.READ_COST, "~8 input tokens per read")
        source, samples = reader.read_quota("sub", SECRET, NOW)
        self.assertEqual(source, "read")
        self.assertEqual(json.loads(http.calls[-1][4])["max_tokens"], 0)
        self.assertEqual([(s["window"], s["utilization"], s["resets_at"]) for s in samples],
                         [("five_hour", 0.02, "2026-12-07T13:00:00.000Z"),
                          ("seven_day", 0.78, "2026-12-13T05:00:00.000Z")])

    def test_no_source_has_no_reader(self):
        self.assertIsNone(Readers(SqliteQuota(self.conn)).reader_for(None))
        self.assertIsNone(Readers(SqliteQuota(self.conn)).reader_for("api:anthropic-messages"))

    def test_huyide_key_usage_has_a_reader(self):
        from omi_board.quota.adapters.huyide_key_usage_api import HuyideKeyUsageApi
        self.assertIsInstance(Readers(SqliteQuota(self.conn)).reader_for("huyide-key-usage"), HuyideKeyUsageApi)

    def test_opencode_go_has_a_reader(self):
        from omi_board.quota.adapters.opencode_go_usage_api import OpencodeGoUsageApi
        self.assertIsInstance(Readers(SqliteQuota(self.conn)).reader_for("opencode-go"), OpencodeGoUsageApi)

    def test_revid_account_has_a_reader(self):
        from omi_board.quota.adapters.revid_account_api import RevidAccountApi
        self.assertIsInstance(Readers(SqliteQuota(self.conn)).reader_for("revid-account"), RevidAccountApi)

    def test_sources_match_the_registry(self):
        self.assertEqual(list(SOURCES), list(QUOTA_SOURCES))

    def test_every_supported_subscription_has_a_reader(self):
        self.assertTrue(all(s["id"] in SOURCES for s in subscriptions() if s["supported"]))

    def test_registries_import_alone(self):
        # Catches: an import cycle that works only when settings or quota is imported first.
        for mod in ("omi_board.shared.domain.providers", "omi_board.shared.domain.harnesses",
                    "omi_board.shared.domain.quota_sources",
                    "omi_board.quota.adapters.claude_subscription_api", "omi_board.quota.adapters.readers",
                    "omi_board.quota.domain.harness_events", "omi_board.quota.use_cases.record",
                    "omi_board.entry.wiring"):
            r = subprocess.run([sys.executable, "-c", f"import {mod}"], cwd=SCRIPTS, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{mod}: {r.stderr[-300:]}")


if __name__ == "__main__":
    unittest.main()
