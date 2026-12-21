"""omi_board.quota.use_cases.threshold_usage: each account's highest current utilization, for the pick."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.accounts.use_cases.edit_account import edit_account as edit_account_case
from omi_board.accounts.use_cases.rest_account import rest_account as rest_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports
from omi_board.quota.use_cases.record import record
from omi_board.quota.use_cases.threshold_usage import threshold_usage
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rate_limit_event.jsonl"
EVENT = FIXTURE.read_text(encoding="utf-8").splitlines()[1]   # five_hour 0.2 until 13:00, seven_day 0.7
NOW = "2026-12-07T10:00:00Z"


class ThresholdUsage(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "A", "subscription", "t", secret="tok-A-secret-0000")
            add_account_case(accounts_ports(self.conn), "B", "subscription", "t", secret="tok-B-secret-0000")
            record(quota_ports(self.conn), "A", EVENT, "squad", NOW)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def test_highest_live_window_and_unknown_left_out(self):
        # Catches: the lower window used for the threshold, or an account without samples counted as 0 % used.
        self.assertEqual(threshold_usage(quota_ports(self.conn), NOW), {"A": 0.7})

    def test_passed_reset_is_not_usage(self):
        # Catches: a window that already reset still holding the account above the threshold.
        self.assertEqual(threshold_usage(quota_ports(self.conn), "2026-12-14T00:00:00+00:00"), {})

    def test_hourly_window_counts(self):
        # Catches: threshold_usage reading only the Claude windows, so an hourly account looks unused.
        with transaction(self.conn):
            quota_ports(self.conn).quota.store_samples(
                self.conn.execute("SELECT id FROM accounts WHERE name='B'").fetchone()[0],
                [{"window": "hourly", "utilization": 0.95, "resets_at": "2026-12-07T11:00:00.000Z",
                  "status": "allowed"}], NOW, "read")
        self.assertEqual(threshold_usage(quota_ports(self.conn), NOW)["B"], 0.95)


if __name__ == "__main__":
    unittest.main()
