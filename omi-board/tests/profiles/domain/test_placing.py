"""omi_board.profiles.domain.placing: where a profile goes in its role + level."""
import unittest

from omi_board.profiles.domain.placing import default_position, place


def row(name, kind=None, price=None):
    return {"name": name, "kind": kind, "price": price}


def pinned(kind, price_in=None, price_out=None):
    return {"kind": kind, "price_input": price_in, "price_output": price_out}


class Placing(unittest.TestCase):
    def test_default_position_subscription_after_subscriptions(self):
        group = [row("a"), row("b", "api", 3.0)]
        self.assertEqual(default_position(group, None), 2)
        self.assertEqual(default_position(group, pinned("subscription")), 2)

    def test_default_position_api_by_price(self):
        group = [row("s"), row("dear", "api", 3.0), row("cheap", "api", 1.37)]
        self.assertEqual(default_position(group, pinned("api", 1.0, 0.37)), 2)
        self.assertEqual(default_position(group, pinned("api", 5.0, 4.0)), 4)
        self.assertEqual(default_position(group, pinned("api")), 4)

    def test_place_clamps_and_shifts(self):
        names, position = place(["a", "b", "c"], "c", 1)
        self.assertEqual((names, position), (["c", "a", "b"], 1))
        names, position = place(["a", "b"], "b", 9)
        self.assertEqual((names, position), (["a", "b"], 2))


if __name__ == "__main__":
    unittest.main()
