import unittest

import helpers  # noqa: F401
from omi_lint.shared.domain.stacks import (
    STACKS, WEB_EXTS, StackRules, to_kebab, to_pascal, to_snake, typescript_names,
)


class Stacks(unittest.TestCase):
    def test_name_converters(self):
        self.assertEqual(to_snake("OrderItem"), "order_item")
        self.assertEqual(to_kebab("OrderItem"), "order-item")
        self.assertEqual(to_pascal("order_item"), "OrderItem")

    def test_every_stack_has_rules(self):
        self.assertTrue(all(isinstance(rules, StackRules) for rules in STACKS.values()))

    def test_typescript_stack_rules(self):
        names = list(STACKS)
        self.assertEqual(names[names.index("nextjs") + 1], "typescript")
        rules = STACKS["typescript"]
        self.assertEqual(rules.exts, WEB_EXTS)
        self.assertEqual(rules.fix, "move into src/features/<feature>/, src/shared/ or src/entry/")
        self.assertIs(rules.names, typescript_names)

    def test_typescript_names(self):
        self.assertIsNone(typescript_names(["src", "features", "order-items"], 2, False))
        self.assertIsNone(typescript_names(["src", "features", "orders", "domain", "orderList.tsx"], 4, True))
        self.assertIsNone(typescript_names(["src", "features", "orders", "domain", "order.test.ts"], 4, True))
        self.assertEqual(typescript_names(["src", "features", "Orders"], 2, False),
                         ("folder 'Orders' is not kebab-case", "orders"))
        self.assertEqual(typescript_names(["src", "features", "orders", "domain", "Order.ts"], 4, True),
                         ("'Order.ts' is not camelCase or kebab-case", "order.ts"))


if __name__ == "__main__":
    unittest.main()
