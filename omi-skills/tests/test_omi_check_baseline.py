"""omi-check baseline: accept existing violations, report only new ones, rewrite only on --write-baseline."""
import json
import tempfile
import unittest
from pathlib import Path

from helpers import make_project, run_main

CFG = {"apps": [{"path": "api", "stack": "go"}]}


def baseline_keys(root):
    return json.loads((Path(root) / ".omi-skills" / "baseline.json").read_text(encoding="utf-8"))["violations"]


class Baseline(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_write_baseline_then_clean(self):
        # Catches: an existing project being blocked by its legacy violations after setup.
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": ""})
        code, out = run_main(["--root", str(root), "--write-baseline"])
        self.assertEqual(code, 0)
        self.assertIn("omi-check: baseline written (2)", out)
        self.assertEqual(len(baseline_keys(root)), 2)
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines()[-1], "omi-check: OK (2 in baseline)")

    def test_baseline_filters_without_rewriting(self):
        # Catches: new violations hidden by the baseline, or a check silently dropping keys of
        # files that are only absent for now (another branch), which then block when they return.
        from omi_check import cli
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": ""})
        run_main(["--root", str(root), "--write-baseline"])
        (root / "api/a.go").rename(root / "a.tmp")
        (root / "api/c.go").write_text("", encoding="utf-8")
        result = cli.run_check(root)
        self.assertEqual([v.path for v in result.new], ["api/c.go"])
        self.assertEqual(result.baselined, 1)
        self.assertEqual(len(baseline_keys(root)), 2)
        (root / "a.tmp").rename(root / "api/a.go")
        self.assertEqual([v.path for v in cli.run_check(root).new], ["api/c.go"])

    def test_baseline_key_ignores_line_numbers(self):
        # Catches: a baselined violation resurfacing when its line number moves.
        from omi_check import store
        from omi_check.model import Violation
        root = make_project(self.tmp, CFG, {"api/internal/x/y.go": ""})
        v1 = Violation("db-name", "api/migrations/1.sql", 3, "bad", "fix")
        v2 = Violation("db-name", "api/migrations/1.sql", 9, "bad", "fix")
        store.write_baseline(root, [v1.key])
        self.assertEqual(store.filter_new(root, [v2]), ([], 1))

    def test_state_dir_gitignore(self):
        # Catches: local state files (state.json, stop-guard) ending up in version control.
        root = make_project(self.tmp, CFG, {"api/a.go": ""})
        run_main(["--root", str(root), "--write-baseline"])
        ignore = (root / ".omi-skills" / ".gitignore").read_text(encoding="utf-8").split()
        self.assertIn("state.json", ignore)
        self.assertIn("stop-guard", ignore)
        self.assertNotIn("baseline.json", ignore)

    def test_summary_counts_per_rule(self):
        # Catches: setup having to count violations itself instead of reading one summary.
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": "", "api/c.go": "", "api/d.go": ""})
        code, out = run_main(["--root", str(root), "--summary", "--warn"])
        lines = out.strip().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "layout: 4")
        self.assertEqual(sum(1 for line in lines if line.startswith("  ")), 3)
        self.assertEqual(lines[-1], "omi-check: 4 new violation(s) (0 in baseline)")


if __name__ == "__main__":
    unittest.main()
