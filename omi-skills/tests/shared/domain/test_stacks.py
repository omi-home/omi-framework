import unittest

import helpers  # noqa: F401
from omi_skills.shared.domain.stacks import STACKS, StackRules, to_kebab, to_pascal, to_snake


class Stacks(unittest.TestCase):
    def test_name_converters(self):
        self.assertEqual(to_snake("OrderItem"), "order_item")
        self.assertEqual(to_kebab("OrderItem"), "order-item")
        self.assertEqual(to_pascal("order_item"), "OrderItem")

    def test_every_stack_has_rules(self):
        self.assertTrue(all(isinstance(rules, StackRules) for rules in STACKS.values()))


if __name__ == "__main__":
    unittest.main()
