"""omi_board.quota.adapters.sqlite_quota: samples, the squad's use in a window, and the account columns quota writes."""
import sqlite3
import tempfile
import unittest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.entry.wiring import accounts_ports
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.quota.adapters.sqlite_quota import SqliteQuota
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

NOW = "2026-12-07T10:00:00.000Z"
FIVE = {"window": "five_hour", "utilization": 0.2, "resets_at": "2026-12-07T13:00:00.000Z", "status": "allowed"}


class SqliteQuotaTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "A", "subscription", "t", secret="tok-A-secret-0000")
            add_account_case(accounts_ports(self.conn), "off", "subscription", "t", secret="tok-B-secret-0000")
            edit_account_case(accounts_ports(self.conn), "A", "t", enabled=True)
        self.quota = SqliteQuota(self.conn)
        self.id = accounts_ports(self.conn).accounts.account( "A")["id"]

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_store_samples_keeps_known_windows_and_prunes(self):
        # Catches: an unknown window stored, or a sample older than eight days kept.
        with self.quota.transaction():
            self.quota.store_samples(self.id, [FIVE], "2026-11-28T10:00:00.000Z", "run")
            self.quota.store_samples(self.id, [FIVE, {**FIVE, "window": "seven_day_opus"}], NOW, "read")
        rows = self.conn.execute("SELECT window, observed_at, source FROM account_usage_samples").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("five_hour", NOW, "read")])
        self.assertEqual(self.quota.live_sample(self.id, "five_hour", NOW)["utilization"], 0.2)
        self.assertIsNone(self.quota.live_sample(self.id, "five_hour", "2026-12-07T13:00:00.000Z"))

    def test_store_balance_sample(self):
        # Catches: a balance not stored, an older one shown as the balance, or old balance rows never pruned.
        bal = {"shape": "balance", "amount": 58675905.0, "unit": "tokens", "limit": 100000000.0, "money": None,
               "currency": None, "plan": "api_token", "limits": {"per_minute": None, "concurrent": None},
               "expires_at": "2027-01-09T00:05:29.622Z"}
        with self.quota.transaction():
            self.quota.store_samples(self.id, [{**bal, "amount": 1.0}], "2026-11-28T10:00:00.000Z", "read")
            self.quota.store_samples(self.id, [bal], "2026-12-07T09:00:00.000Z", "read")
        usage = self.quota.usage(self.id, "A", NOW)
        self.assertEqual({k: v for k, v in usage["balance"].items() if k not in ("observed_at", "source")}, bal)
        self.assertEqual(usage["balance"]["observed_at"], "2026-12-07T09:00:00.000Z")
        with self.quota.transaction():
            self.quota.store_samples(self.id, [{**bal, "amount": 7.0}], NOW, "read")
        usage = self.quota.usage(self.id, "A", NOW)
        self.assertEqual((usage["balance"]["amount"], usage["balance"]["observed_at"], usage["observed_at"]),
                         (7.0, NOW, NOW))
        self.assertEqual(self.conn.execute("SELECT count(*) FROM account_balance_samples").fetchone()[0], 2)
        self.assertEqual([(r["name"], r["newest"]) for r in self.quota.enabled_accounts()], [("A", NOW)])

    def test_usage_and_account_lists(self):
        with self.quota.transaction():
            self.quota.store_samples(self.id, [FIVE], NOW, "run")
        usage = self.quota.usage(self.id, "A", NOW)
        self.assertEqual((usage["seven_day"], usage["squad"]["five_hour"], usage["source"]),
                         (None, {"tokens": 0, "cost": 0}, "run"))
        self.assertEqual([r["name"] for r in self.quota.accounts()], ["A", "off"])
        self.assertEqual([(r["name"], r["newest"]) for r in self.quota.enabled_accounts()], [("A", NOW)])

    def test_last_error_and_retry_after(self):
        # Catches: a read's error written without its history row.
        with self.quota.transaction():
            self.quota.set_last_error("A", "HTTP 401", "t")
            self.quota.set_usage_retry_after("A", NOW)
        self.assertEqual(self.quota.usage_retry_after("A"), NOW)
        event = self.conn.execute("SELECT field, old_value, new_value FROM settings_events ORDER BY id DESC").fetchone()
        self.assertEqual(tuple(event), ("last_error", None, "HTTP 401"))
        with self.assertRaisesRegex(BoardError, "unknown account 'X'"):
            self.quota.usage_retry_after("X")


    def test_board_errors_is_a_locked_board(self):
        # Catches: the use case unable to tell a locked board from a failed read.
        self.assertEqual(SqliteQuota.board_errors, (sqlite3.OperationalError,))


if __name__ == "__main__":
    unittest.main()
