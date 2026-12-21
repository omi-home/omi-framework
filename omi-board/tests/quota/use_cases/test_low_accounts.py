"""omi_board.quota.use_cases.low_accounts: accounts whose balance is at its minimum or expired."""
import tempfile
import unittest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports
from omi_board.quota.use_cases.low_accounts import low_accounts
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

NOW = "2026-12-07T10:00:00.000Z"
BALANCE = {"shape": "balance", "amount": 58675905.0, "unit": "tokens", "limit": 100000000.0, "money": None,
           "currency": None, "plan": "api_token", "limits": {"per_minute": None, "concurrent": None},
           "expires_at": "2027-01-09T00:05:29.622Z"}


class LowAccounts(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "huy", "api", "t", protocol="openai-chat", base_url="https://x.test", secret="k-huy-secret-0000")
            edit_account_case(accounts_ports(self.conn), "huy", "t", enabled=True)
            self.conn.execute("UPDATE accounts SET quota_source='huyide-key-usage' WHERE name='huy'")
        self.id = self.conn.execute("SELECT id FROM accounts WHERE name='huy'").fetchone()[0]
        self.store(BALANCE)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def store(self, balance):
        with transaction(self.conn):
            quota_ports(self.conn).quota.store_samples(self.id, [balance], NOW, "read")

    def set(self, **fields):
        # Straight to the column: the balance quota sources are not registered yet, and edit_account checks them.
        with transaction(self.conn):
            for column, value in fields.items():
                self.conn.execute(f"UPDATE accounts SET {column}=? WHERE name='huy'", (value,))

    def low(self):
        return low_accounts(quota_ports(self.conn), NOW)

    def test_min_balance(self):
        # Catches: the comparison reversed, or an unset minimum treated as 0.
        self.set(min_balance=60000000)
        self.assertEqual(self.low(), {"huy"})
        self.set(min_balance=1000)
        self.assertEqual(self.low(), set())

    def test_null_source_is_never_low(self):
        # Catches: an API account with no quota source being skipped by an old balance.
        self.set(quota_source=None)
        self.store({**BALANCE, "expires_at": "2026-12-01T00:00:00.000Z"})
        self.assertEqual(self.low(), set())
    def test_expired_without_minimum(self):
        self.store({**BALANCE, "expires_at": "2026-12-01T00:00:00.000Z"})
        self.assertEqual(self.low(), {"huy"})

        self.set(min_balance=60000000, enabled=0)
        self.assertEqual(self.low(), set())

    def test_unjudgeable_balance_is_skipped(self):
        # Catches: one stored expires_at that is not a stamp stopping every pick.
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "bad", "api", "t", protocol="openai-chat", base_url="https://x.test", secret="k-bad-secret-0000")
            edit_account_case(accounts_ports(self.conn), "bad", "t", enabled=True)
            self.conn.execute("UPDATE accounts SET quota_source='huyide-key-usage' WHERE name='bad'")
        bad = self.conn.execute("SELECT id FROM accounts WHERE name='bad'").fetchone()[0]
        with transaction(self.conn):
            quota_ports(self.conn).quota.store_samples(bad, [{**BALANCE, "expires_at": "soon"}], NOW, "read")
        self.store({**BALANCE, "expires_at": "2026-12-01T00:00:00.000Z"})
        self.assertEqual(self.low(), {"huy"})


if __name__ == "__main__":
    unittest.main()
