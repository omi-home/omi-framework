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

    def test_typescript_rules_match_omi_lint(self):
        # Catches: setup's TypeScript layout, fix text or naming drifting from what omi-lint checks.
        from omi_lint.shared.domain.stacks import STACKS as LINT_STACKS
        mine, theirs = STACKS["typescript"], LINT_STACKS["typescript"]
        self.assertEqual((mine.exts, mine.allowed, mine.fix, mine.next_app, mine.db_project),
                         (theirs.exts, theirs.allowed, theirs.fix, theirs.next_app, theirs.db_project))
        cases = ((["src", "features", "orders", "domain", "orderService.ts"], 4, True, None),
                 (["src", "features", "Orders"], 2, False, ("folder 'Orders' is not kebab-case", "orders")),
                 (["src", "features", "orders", "domain", "Order.ts"], 4, True,
                  ("'Order.ts' is not camelCase or kebab-case", "order.ts")))
        for parts, i, is_file, want in cases:
            with self.subTest(parts=parts, is_file=is_file):
                self.assertEqual(mine.names(parts, i, is_file), want)
                self.assertEqual(mine.names(parts, i, is_file), theirs.names(parts, i, is_file))


if __name__ == "__main__":
    unittest.main()
