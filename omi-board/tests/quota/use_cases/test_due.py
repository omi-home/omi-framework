"""omi_board.quota.use_cases.due: the accounts the web server's poller reads now."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports, settings_ports
from omi_board.settings.use_cases.set_setting import set_setting
from omi_board.quota.use_cases.due import due
from omi_board.quota.use_cases.record import record
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]
NOW = "2026-12-07T10:00:00Z"


class Due(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        self.do(add_account_case, "A", "subscription", "t", secret="tok-A-secret-0000", models=["sonnet"])
        self.do(add_account_case, "B", "subscription", "t", secret="tok-B-secret-0000", models=["sonnet"])

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def do(self, fn, *args, **kwargs):
        ports = quota_ports(self.conn) if fn is record else accounts_ports(self.conn) if fn in (add_account_case, edit_account_case, rest_account_case) else settings_ports(self.conn) if fn is set_setting else self.conn
        with transaction(self.conn):
            return fn(ports, *args, **kwargs)

    def test_due_respects_interval_rest_and_off(self):
        # Catches: the poller reading a fresh, resting or disabled account, retrying a failed one every tick,
        # or reading at all once the interval is 0.
        for name in ("C", "D"):
            self.do(add_account_case, name, "subscription", "t", secret=f"tok-{name}-secret-0000")
        self.do(add_account_case, "ds", "api", "t", protocol="anthropic-messages", base_url="https://d", secret="k")
        self.do(record, "A", EVENT, "squad", "2026-12-07T09:49:00Z")   # 11 min old
        self.do(record, "B", EVENT, "squad", "2026-12-07T09:55:00Z")   # 5 min old
        self.do(rest_account_case, "C", "2026-12-07T12:00:00Z", "usage limit", "t")
        self.do(edit_account_case, "D", "t", enabled=False)
        p = quota_ports(self.conn)
        self.assertEqual(due(p, NOW, {}), ["A"])
        self.assertEqual(due(p, NOW, {"A": "2026-12-07T09:58:00.000Z"}), [])
        self.assertEqual(due(p, NOW, {"A": "2026-12-07T09:49:00.000Z"}), ["A"])
        self.do(set_setting, "quota_refresh_minutes", 0, "t")
        self.assertEqual(due(p, NOW, {}), [])


    def test_due_skips_an_account_without_a_quota_source(self):
        # Catches: the poller choosing the reader by provider, so a subscription opted out of quota reads is read.
        self.do(edit_account_case, "B", "t", quota_source=None)
        self.assertEqual(due(quota_ports(self.conn), NOW, {}), ["A"])

if __name__ == "__main__":
    unittest.main()
