"""walk_hits: marker lines from a plain walk."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.debt.adapters import walk_hits  # noqa: E402
from omi_skills.debt.adapters.walk_hits import WalkHits  # noqa: E402


class WalkHitsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def put(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_skips_node_modules(self):
        # Catches: dependency folders walked when there is no .gitignore.
        self.put("src/a.py", "# shortcut: x, y\n")
        self.put("node_modules/lib/i.js", "// shortcut: vendored, x\n")
        self.assertEqual(WalkHits().hits(self.root, "", "shortcut"), [("src/a.py", 1, "# shortcut: x, y")])

    def test_skips_files_over_max_bytes(self):
        # Catches: bundles and data files read whole.
        self.put("big.py", "# shortcut: x, y\n" + "a" * walk_hits.MAX_BYTES)
        self.put("small.py", "# shortcut: x, y\n")
        self.assertEqual([h[0] for h in WalkHits().hits(self.root, "", "shortcut")], ["small.py"])


if __name__ == "__main__":
    unittest.main()
