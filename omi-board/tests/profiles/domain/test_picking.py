"""omi_board.profiles.domain.picking: resting, below-threshold and the pick order."""
import unittest

from omi_board.profiles.domain.picking import above, answer, below, order, resting

NOW = "2026-12-07T10:00:00.000Z"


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
        self.assertTrue(is_below(account("A", kind="api")))        # api accounts count as below
        self.assertTrue(below(100, {"A": 1.0})(account("A")))      # threshold 100: everything is below

    def test_above_is_the_opposite_of_below(self):
        is_above = above(below(90, {"A": 0.5, "B": 0.95}))
        self.assertFalse(is_above(account("A")))
        self.assertTrue(is_above(account("B")))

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
