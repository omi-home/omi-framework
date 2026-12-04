"""omi_debt.py: the shortcut ledger is built by a script, not by the model."""
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
import omi_debt  # noqa: E402

FILES = {
    ".gitignore": "gen/\n",
    "src/cache.py": "x = {}  # shortcut: in-memory dict, move to redis when >1 instance\n",
    "src/api.ts": "retry(1) // shortcut: no backoff\n",
    "src/q.sql": "SELECT 1; -- shortcut: full scan, add index past 1M rows\n",
    "src/view.css": "a {} /* shortcut: fixed width, fluid when mobile ships */\n",
    "src/strings.py": "label = 'shortcut: Ctrl+S'\n",
    "gen/out.py": "# shortcut: generated, x\n",
    "node_modules/lib/i.js": "// shortcut: vendored, x\n",
    "docs/lean.md": "`# shortcut: example, docs only`\n",
}
EXPECTED = [
    ("src/api.ts", 1, "no backoff", "", True),
    ("src/cache.py", 1, "in-memory dict", "move to redis when >1 instance", False),
    ("src/q.sql", 1, "full scan", "add index past 1M rows", False),
    ("src/view.css", 1, "fixed width", "fluid when mobile ships", False),
]


class Ledger(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_project(self._tmp.name, None, FILES)

    def tearDown(self):
        self._tmp.cleanup()

    def rows(self, **kw):
        return [(r["path"], r["line"], r["ceiling"], r["upgrade"], r["no_trigger"])
                for r in omi_debt.ledger(self.root, **kw)]

    def test_with_git(self):
        # Catches: gitignored, dependency or doc hits in the ledger; prose without a comment marker.
        self.assertEqual(self.rows(), EXPECTED)

    def test_without_git(self):
        # Catches: the fallback walk disagreeing with git (minus .gitignore, which needs git).
        with mock.patch.object(omi_debt, "_git_hits", return_value=None):
            rows = self.rows()
        self.assertEqual([r for r in rows if not r[0].startswith("gen/")], EXPECTED)

    def test_render_and_folder(self):
        # Catches: missing no-trigger tag or summary; a folder argument ignored.
        text = omi_debt.render(omi_debt.ledger(self.root))
        self.assertIn("  1: ceiling: no backoff. [no-trigger]", text)
        self.assertTrue(text.endswith("4 markers, 1 with no trigger."))
        self.assertEqual(omi_debt.render(omi_debt.ledger(self.root, folder="docs")),
                         "No shortcut debt. Clean ledger.")


if __name__ == "__main__":
    unittest.main()
