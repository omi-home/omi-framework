"""omi_board.profiles.domain.picking: resting, below-threshold and the pick order."""
import unittest

from omi_board.profiles.domain.picking import answer, below, order, rest_of, resting

NOW = "2026-12-07T10:00:00.000Z"
PAST = "2026-12-07T09:00:00.000Z"
LATER = "2026-12-07T12:00:00.000Z"
LATEST = "2026-12-07T15:00:00.000Z"


def account(name, kind="subscription", resting_until=None):
    return {"name": name, "kind": kind, "protocol": None, "auth_header": None, "base_url": None,
            "fast_model": None, "resting_until": resting_until, "enabled": 1, "secret": b"x"}


PROFILE = {"name": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet",
           "effort": "medium", "level": "medium"}


class Picking(unittest.TestCase):
    def test_resting(self):
        self.assertTrue(resting(account("A", resting_until="2026-12-07T12:00:00.000Z"), NOW))
        self.assertFalse(resting(account("A", resting_until="2026-12-07T09:00:00.000Z"), NOW))
        self.assertFalse(resting(account("A"), NOW))

    def test_rest_of(self):
        # Catches: a full subscription still runnable, an own rest hidden by the threshold reason,
        # or the earlier of the two stops used instead of the later.
        self.assertIsNone(rest_of(account("A"), NOW))
        self.assertIsNone(rest_of(account("A"), NOW, {"A": PAST}))
        self.assertEqual(rest_of(account("A"), NOW, {"A": LATER}),
                         (LATER, f"over the quota threshold, resting until {LATER}"))
        self.assertEqual(rest_of(account("A", resting_until=LATER), NOW),
                         (LATER, f"resting until {LATER}"))
        self.assertEqual(rest_of(account("A", resting_until=PAST), NOW, {"A": LATER}),
                         (LATER, f"over the quota threshold, resting until {LATER}"))
        self.assertEqual(rest_of(account("A", resting_until=LATER), NOW, {"A": LATEST}),
                         (LATEST, f"over the quota threshold, resting until {LATEST}"))
        self.assertEqual(rest_of(account("A", resting_until=LATEST), NOW, {"A": LATER}),
                         (LATEST, f"resting until {LATEST}"))
        self.assertEqual(rest_of(account("A", resting_until=LATEST), NOW, {"A": LATEST}),
                         (LATEST, f"resting until {LATEST}"))

    def test_answer_shape(self):
        picked = answer(PROFILE, account("A"))
        self.assertEqual(picked, {"profile": "engineer", "role": "engineer", "harness": "claudecode",
                                  "model": "sonnet", "effort": "medium", "account": "A", "kind": "subscription",
                                  "protocol": None, "auth_header": None, "base_url": None, "fast_model": None,
                                  "level": "medium"})

    def test_below_threshold(self):
        # Catches: an account at/above quota_threshold counting as below, or unknown usage counting as above.
        is_below = below(90, {"A": 0.5, "B": 0.95})
        self.assertTrue(is_below(account("A")))
        self.assertFalse(is_below(account("B")))
        self.assertTrue(is_below(account("C")))                    # unknown usage counts as below
        self.assertTrue(is_below(account("A", kind="api")))        # an api account with a sample obeys the threshold
        self.assertFalse(below(90, {"A": 0.95})(account("A", kind="api")))
        self.assertFalse(below(90, {"A": 0.5}, {"A"})(account("A")))   # an account in `low` is never below
        self.assertTrue(below(100, {"A": 1.0})(account("A")))      # threshold 100: everything is below

    def test_least_used_order(self):
        # Catches: the 40% account picked over the 10% one under least_used.
        candidates = [(PROFILE, account("A")), (PROFILE, account("B"))]
        picked = order(candidates, "least_used", {"A": 0.40, "B": 0.10}, 90, {"A": 0, "B": 0}, {})
        self.assertEqual([c[1]["name"] for c in picked], ["B", "A"])

    def test_priority_mode_keeps_todays_order_below_first(self):
        candidates = [(PROFILE, account("A")), (PROFILE, account("B"))]
        picked = order(candidates, "priority", {"A": 0.95, "B": 0.10}, 90, {}, {})
        self.assertEqual([c[1]["name"] for c in picked], ["B", "A"])

    def test_round_robin_oldest_last_run_first(self):
        candidates = [(PROFILE, account("A")), (PROFILE, account("B"))]
        picked = order(candidates, "round_robin", {}, 90, {},
                       {"A": "2026-12-07T02:00:00.000Z", "B": "2026-12-07T01:00:00.000Z"})
        self.assertEqual([c[1]["name"] for c in picked], ["B", "A"])


if __name__ == "__main__":
    unittest.main()
