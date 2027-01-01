"""omi_board.quota.use_cases.full_accounts: subscriptions at the quota threshold, for the pick."""
import tempfile
import unittest

from helpers import make_root
from omi_board.accounts.use_cases.add_account import add_account as add_account_case
from omi_board.entry.wiring import accounts_ports, quota_ports, settings_ports
from omi_board.quota.use_cases.full_accounts import full_accounts
from omi_board.settings.use_cases.set_setting import set_setting
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

NOW = "2026-12-07T10:00:00Z"
FIVE = "2026-12-07T12:00:00.000Z"
SEVEN = "2026-12-13T10:00:00.000Z"


class FullAccounts(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "A", "subscription", "t", secret="tok-A-secret-0000",
                             models=["sonnet"])
            add_account_case(accounts_ports(self.conn), "B", "subscription", "t", secret="tok-B-secret-0000",
                             models=["sonnet"])
        self.set("quota_threshold", 70)
        self.set("quota_stop", "on")

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def set(self, key, value):
        with transaction(self.conn):
            set_setting(settings_ports(self.conn), key, value, "t")

    def sample(self, name, window, utilization, resets_at=FIVE):
        aid = self.conn.execute("SELECT id FROM accounts WHERE name=?", (name,)).fetchone()[0]
        with transaction(self.conn):
            quota_ports(self.conn).quota.store_samples(
                aid, [{"window": window, "utilization": utilization, "resets_at": resets_at,
                       "status": "allowed"}], NOW, "read")

    def test_at_the_threshold_and_below(self):
        # Catches: only A over the threshold named, with the reset of its window, or B counted as full.
        self.sample("A", "five_hour", 0.75)
        self.sample("B", "five_hour", 0.2)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {"A": FIVE})

    def test_exactly_at_the_threshold_is_full(self):
        # Catches: a strict `>` instead of `>=` letting a subscription at 70% run.
        self.sample("A", "five_hour", 0.70)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {"A": FIVE})

    def test_latest_reset_of_over_threshold_windows(self):
        # Catches: the first over-threshold window's reset used instead of the latest one.
        self.sample("A", "five_hour", 0.8)
        self.sample("A", "seven_day", 0.9, SEVEN)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {"A": SEVEN})

    def test_only_over_threshold_window_sets_the_reset(self):
        # Catches: a below-threshold window's reset chosen because it is later.
        self.sample("A", "five_hour", 0.8)
        self.sample("A", "seven_day", 0.3, SEVEN)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {"A": FIVE})

    def test_hourly_window_counts(self):
        # Catches: only the Claude windows read, so an hourly subscription over the threshold runs.
        self.sample("A", "hourly", 0.95)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {"A": FIVE})

    def test_no_sample_or_passed_reset_can_run(self):
        # Catches: an account with no samples treated as full, or a reset window still holding it.
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {})
        self.sample("A", "five_hour", 0.75)
        self.assertEqual(full_accounts(quota_ports(self.conn), "2026-12-14T00:00:00Z"), {})

    def test_api_account_over_the_threshold_can_run(self):
        # Catches: an API account stopped by a subscription's threshold.
        with transaction(self.conn):
            add_account_case(accounts_ports(self.conn), "API", "api", "t", protocol="anthropic-messages",
                             base_url="https://x", secret="sk-api-0000", models=["m"])
        self.sample("API", "five_hour", 0.95)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {})

    def test_threshold_100_is_off(self):
        # Catches: quota_threshold 100 still stopping a subscription at its limit.
        self.set("quota_threshold", 100)
        self.sample("A", "five_hour", 1.0)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {})

    def test_quota_stop_off_is_off(self):
        # Catches: a sample above quota_threshold stopping picks when quota_stop is off.
        self.set("quota_stop", "off")
        self.sample("A", "five_hour", 0.75)
        self.assertEqual(full_accounts(quota_ports(self.conn), NOW), {})


if __name__ == "__main__":
    unittest.main()
