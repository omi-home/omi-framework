"""Shared domain squad: verify entries, path coverage, and the workspace label."""
import dataclasses
import unittest
from pathlib import PurePath

import helpers  # noqa: F401
from omi_squad.shared.domain.errors import ConfigError
from omi_squad.shared.domain import squad
from omi_squad.shared.domain.squad import Squad, coverage_of, covers, label_of, lint_entries, verify_entries


class VerifyEntries(unittest.TestCase):
    def test_verify_entries(self):
        app = {"path": "fw", "verify": ["a", {"run": "b", "paths": ["./omi-squad/", "x.py"]}, {"run": "c"}]}
        self.assertEqual(verify_entries(app), [("a", []), ("b", ["omi-squad", "x.py"]), ("c", [])])

    def test_verify_entries_rejects_bad_entry(self):
        # Catches: a KeyError/AttributeError crash on a malformed verify entry instead of a config message.
        for bad in ({"paths": ["a"]}, 42, {"run": ""}):
            with self.assertRaisesRegex(ConfigError, "'verify' entry 2 needs a non-empty 'run'"):
                verify_entries({"path": "fw", "verify": ["ok", bad]})

    def test_coverage_of(self):
        app = {"path": "fw", "verify": ["a", {"run": "b", "coverage": "c.out"}, {"run": "d"}]}
        self.assertEqual([coverage_of(app, c) for c in ("a", "b", "d", "other")], [None, "c.out", None, None])

    def test_lint_entries(self):
        app = {"path": "fw", "verify": ["v"], "lint": ["a", {"run": "b", "paths": ["./x/"]}]}
        self.assertEqual(lint_entries(app), [("a", []), ("b", ["x"])])
        self.assertEqual(lint_entries({"path": "fw", "verify": ["v"]}), [])

    def test_lint_entries_name_their_key_in_the_error(self):
        # Catches: a broken `lint` entry reported as a `verify` one, so the user looks in the wrong list.
        with self.assertRaisesRegex(ConfigError, "fw: 'lint' entry 2 needs a non-empty 'run'"):
            lint_entries({"path": "fw", "verify": ["v"], "lint": ["ok", {"paths": ["a"]}]})

    def test_covers(self):
        self.assertTrue(covers("fw", "fw", ["omi-squad"], ["omi-squad/tests/t.py"]))
        self.assertFalse(covers("fw", "fw", ["omi-squad"], ["omi-squad-old/t.py", "omi-board/x.js"]))
        self.assertTrue(covers("fw", "fw", ["x.py"], ["x.py"]))
        self.assertTrue(covers("fw", "fw", [], ["anything"]))
        # Catches: a folder entry ("omi-board/") not matching a verify target inside it.
        self.assertTrue(covers("omi-framework", "omi-framework", ["omi-board/tests/web"], ["omi-board/"]))
        self.assertFalse(covers("omi-framework", "omi-framework", ["omi-board/tests/web"], ["omi-squad/"]))
        self.assertTrue(covers("ws/repo/api", "ws/repo", ["orders"], ["api/orders/h.go"]))
        self.assertFalse(covers("ws/repo/api", "ws/repo", ["orders"], ["web/orders/h.ts"]))


class SquadDomain(unittest.TestCase):
    def test_label_stable_and_case_blind(self):
        # Catches: the same workspace getting two labels (and so two sets of containers) on a case-blind disk.
        self.assertEqual(label_of("E:/Orgs/X"), label_of("e:/orgs/x"))
        self.assertNotEqual(label_of("E:/Orgs/X"), label_of("E:/Orgs/Y"))
        self.assertRegex(label_of("E:/Orgs/X"), r"^[0-9a-f]{10}$")

    def test_root_is_a_pure_path(self):
        # Catches: the squad root typed as a concrete Path, so domain and use cases can do file I/O through it.
        self.assertIs({f.name: f.type for f in dataclasses.fields(Squad)}["root"], PurePath)
        self.assertFalse(hasattr(squad, "Path"))


if __name__ == "__main__":
    unittest.main()
