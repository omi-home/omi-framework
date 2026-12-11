"""Shared domain squad: verify entries, path coverage, the workspace label, and the git root holding an app."""
import tempfile
import unittest
from pathlib import Path

from helpers import make_repo, make_root
from omi_squad.shared.domain.errors import ConfigError, SquadError
from omi_squad.shared.adapters.settings_file import repo_of
from omi_squad.shared.domain.squad import covers, label_of, verify_entries

BASE = {"version": 1, "skills": {"apps": []}}


class VerifyEntries(unittest.TestCase):
    def test_verify_entries(self):
        app = {"path": "fw", "verify": ["a", {"run": "b", "paths": ["./omi-squad/", "x.py"]}, {"run": "c"}]}
        self.assertEqual(verify_entries(app), [("a", []), ("b", ["omi-squad", "x.py"]), ("c", [])])

    def test_verify_entries_rejects_bad_entry(self):
        # Catches: a KeyError/AttributeError crash on a malformed verify entry instead of a config message.
        for bad in ({"paths": ["a"]}, 42, {"run": ""}):
            with self.assertRaisesRegex(ConfigError, "'verify' entry 2 needs a non-empty 'run'"):
                verify_entries({"path": "fw", "verify": ["ok", bad]})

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
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_label_stable_and_case_blind(self):
        # Catches: the same workspace getting two labels (and so two sets of containers) on a case-blind disk.
        self.assertEqual(label_of("E:/Orgs/X"), label_of("e:/orgs/x"))
        self.assertNotEqual(label_of("E:/Orgs/X"), label_of("E:/Orgs/Y"))
        self.assertRegex(label_of("E:/Orgs/X"), r"^[0-9a-f]{10}$")

    def test_repo_of(self):
        root = make_root(self.tmp, BASE)
        make_repo(root / "sandbox" / "api")
        (root / "sandbox" / "api" / "cmd").mkdir()
        self.assertEqual(repo_of(root, "sandbox/api"), "sandbox/api")
        self.assertEqual(repo_of(root, "sandbox/api/cmd"), "sandbox/api")
        (root / "plain").mkdir()
        with self.assertRaises(SquadError) as ctx:
            repo_of(root, "plain")
        self.assertIn("plain: not inside a git repository", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
