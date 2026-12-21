"""port_use.unused_methods: port methods no use case calls (pure)."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.port_use import unused_methods


class UnusedMethods(unittest.TestCase):
    def test_method_in_used_is_not_reported(self):
        # Catches: a called port method flagged as unused.
        methods = [(3, "Repo", "find"), (5, "Repo", "save")]
        self.assertEqual(unused_methods(methods, {"find"}), [(5, "Repo", "save")])

    def test_transaction_and_dunders_never_reported(self):
        # Catches: `transaction` (the unit-of-work helper) or a dunder flagged unused.
        methods = [(2, "Repo", "transaction"), (4, "Repo", "__init__"), (6, "Repo", "find")]
        self.assertEqual(unused_methods(methods, set()), [(6, "Repo", "find")])

    def test_unused_method_reported_with_its_line(self):
        # Catches: the violation losing the method's line in ports.py.
        self.assertEqual(unused_methods([(7, "Gate", "check")], {"other"}),
                         [(7, "Gate", "check")])


if __name__ == "__main__":
    unittest.main()
