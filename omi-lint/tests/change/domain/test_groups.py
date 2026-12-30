"""The rule groups of a change and which of them ran clean."""
import unittest

import helpers  # noqa: F401

from omi_lint.change.domain.groups import GROUPS, clean_groups, group_of


class Groups(unittest.TestCase):
    def test_groups_keep_their_order(self):
        self.assertEqual(list(GROUPS), ["architecture", "layout", "database", "scope", "losses", "tests",
                                        "proof", "linters"])

    def test_clean_is_what_ran_without_a_violation_in_order(self):
        self.assertEqual(clean_groups({"linters", "scope", "layout"}, {"layout", "proof"}),
                         [{"group": "scope", "checks": "files outside the task's Files"},
                          {"group": "linters", "checks": "the project's own linter commands"}])
        self.assertEqual(clean_groups(set(), set()), [])

    def test_proof_names_a_real_file(self):
        # Catches: the reviewer told a proof must name a changed file, which it no longer must.
        self.assertEqual(GROUPS["proof"],
                         "each Proof line names a real file and a real test; not whether every branch has one")

    def test_every_rule_has_its_group(self):
        rules = {"architecture": ("layers", "flat", "mirror", "sections", "ports"),
                 "layout": ("layout", "naming"),
                 "database": ("db-entry", "db-name", "db-fk", "db-table", "db-docs"),
                 "scope": ("scope",),
                 "losses": ("lost-tests", "lost-asserts", "lost-comments", "lost-shortcuts"),
                 "tests": ("duplicate-test", "hidden-test", "uncollected-test"),
                 "proof": ("proof",), "linters": ("linters",)}
        for group, names in rules.items():
            for name in names:
                self.assertEqual(group_of(name), group, name)


if __name__ == "__main__":
    unittest.main()
