"""omi_board.quota.domain.samples: known windows, pruning, the rest a hit limit asks for, the poller's due rule."""
import unittest
from datetime import timedelta

from omi_board.quota.domain.samples import (WINDOWS, balance_of, is_due, is_low, known, limit, prune_before,
                                              resting, sample_out)

NOW = "2026-12-07T10:00:00.000Z"
LIMITED = {"window": "five_hour", "utilization": 1.0, "resets_at": "2026-12-07T13:00:00.000Z", "status": "rejected"}


def account(**fields):
    return {"secret": b"x", "resting_until": None, "newest": None, **fields}


class Samples(unittest.TestCase):
    def test_known_and_prune(self):
        self.assertEqual(known([LIMITED, {**LIMITED, "window": "seven_day_opus"}]), [LIMITED])
        self.assertEqual(prune_before(NOW), "2026-11-29T10:00:00.000Z")

    def test_monthly_is_a_known_window_of_30_days(self):
        self.assertEqual(known([{**LIMITED, "window": "monthly"}]), [{**LIMITED, "window": "monthly"}])
        self.assertEqual(WINDOWS["monthly"], timedelta(days=30))

    def test_limit(self):
        # Catches: a hit limit shortening a longer rest, or an allowed window resting the account.
        self.assertEqual(limit([{**LIMITED, "status": "allowed"}], None, NOW), ({"limited": False, "resets_at": None}, None))
        answer = {"limited": True, "resets_at": LIMITED["resets_at"]}
        self.assertEqual(limit([LIMITED], None, NOW),
                         (answer, {"until": LIMITED["resets_at"], "error": "usage limit: five_hour rejected"}))
        self.assertEqual(limit([LIMITED], "2026-12-08T00:00:00.000Z", NOW), (answer, None))
        no_reset = {**LIMITED, "resets_at": None}
        self.assertEqual(limit([no_reset], None, NOW)[0]["resets_at"], "2026-12-07T11:00:00.000Z")

    def test_balance_ignored_by_known_and_limit(self):
        balance = {"shape": "balance", "amount": 1.0, "expires_at": None}
        self.assertEqual(known([balance, LIMITED]), [LIMITED])
        self.assertEqual(balance_of([LIMITED, balance]), balance)
        self.assertIsNone(balance_of([LIMITED]))
        self.assertEqual(limit([balance], None, NOW), ({"limited": False, "resets_at": None}, None))

    def test_is_low(self):
        bal = {"amount": 100.0, "expires_at": None}
        self.assertTrue(is_low(100, bal, NOW))
        self.assertFalse(is_low(99, bal, NOW))
        self.assertFalse(is_low(None, bal, NOW))
        self.assertFalse(is_low(100, None, NOW))
        self.assertTrue(is_low(None, {**bal, "expires_at": NOW}, NOW))
        self.assertFalse(is_low(None, {**bal, "expires_at": "2026-12-07T10:00:00.001Z"}, NOW))

    def test_sample_out_and_resting(self):
        row = {"utilization": 0.2, "resets_at": "r", "status": "allowed", "observed_at": "o", "source": "run", "id": 1}
        self.assertEqual(sample_out(row), {"utilization": 0.2, "resets_at": "r", "status": "allowed",
                                           "observed_at": "o", "source": "run"})
        self.assertTrue(resting({"resting_until": "2026-12-07T11:00:00.000Z"}, NOW))
        self.assertFalse(resting({"resting_until": NOW}, NOW))

    def test_is_due(self):
        self.assertTrue(is_due(account(), None, True, NOW, 10))
        self.assertFalse(is_due(account(), None, False, NOW, 10))
        self.assertFalse(is_due(account(secret=None), None, True, NOW, 10))
        self.assertFalse(is_due(account(resting_until="2026-12-07T11:00:00.000Z"), None, True, NOW, 10))
        self.assertFalse(is_due(account(newest="2026-12-07T09:55:00.000Z"), None, True, NOW, 10))
        self.assertFalse(is_due(account(), "2026-12-07T09:55:00Z", True, NOW, 10))
        self.assertTrue(is_due(account(newest="2026-12-07T09:50:00.000Z"), "2026-12-07T09:50:00Z", True, NOW, 10))


if __name__ == "__main__":
    unittest.main()
