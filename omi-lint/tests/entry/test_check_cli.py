"""omi-check baseline: accept existing violations, report only new ones, rewrite only on --write-baseline."""
import json
import tempfile
import unittest
from pathlib import Path

from helpers import make_project, run_main


def run_lint(argv):
    """Run the omi-lint command (the `check` form reports the off line)."""
    import io
    from contextlib import redirect_stderr, redirect_stdout
    from omi_lint.entry.main import main as lint_main
    buf = io.StringIO()
    with redirect_stdout(buf), redirect_stderr(buf):
        code = lint_main(["check", *argv])
    return code, buf.getvalue()

CFG = {"apps": [{"path": "api", "stack": "go"}]}


def baseline_keys(root):
    return json.loads((Path(root) / ".omi/state/baseline.json").read_text(encoding="utf-8"))["violations"]


MOD = "example.com/shop"
LAYERS = {
    "internal/domain": [],
    "internal/store": ["internal/domain"],
}
MIX_APPS = [
    {"path": "declared", "stack": "go", "layers": LAYERS, "pure_layers": ["internal/domain"]},
    {"path": "plain", "stack": "go"},
    {"path": "web", "stack": "react"},
    {"path": "declared/plugin", "stack": "plugin"},
]


def mix_files():
    return {
        "declared/go.mod": f"module {MOD}\n",
        "declared/internal/store/repo.go": f'package store\nimport "{MOD}/internal/domain"\n',
        "declared/internal/domain/order.go": 'package domain\nimport "net/http"\n',
        "plain/go.mod": f"module {MOD}\n",
        "plain/internal/orders/domain/order.go": 'package domain\nimport "net/http"\n',
        "web/src/features/orders/OrderList.tsx": "export const x = 1\n",
        "declared/plugin/scripts/pkg/__init__.py": "",
        "declared/plugin/scripts/pkg/helpers.py": "",
    }


class DeclaredLayers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_architecture_off_checks_only_the_declared_app(self):
        # Catches: with skills.architecture false, no Go rule at all, or rules for every app.
        root = make_project(self.tmp, {"apps": MIX_APPS, "architecture": False}, mix_files())
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 1)
        self.assertIn("declared/internal/domain/order.go:2: [layers]", out)
        self.assertNotIn("plain/internal/orders/domain/order.go", out)
        self.assertNotIn("declared/plugin/scripts/pkg/helpers.py", out)
        self.assertNotIn("[flat]", out)

    def test_plan_with_architecture_off_checks_only_the_declared_app(self):
        # Catches: with architecture off, a .py of a plugin inside the declared Go app
        # reaching the plugin rules (fix-1 F1/F3).
        root = make_project(self.tmp, {"apps": MIX_APPS, "architecture": False}, mix_files())
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text(
            "# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
            "- Create: `declared/internal/helpers/x.go`\n"
            "- Create: `plain/internal/orders/service.go`\n"
            "- Create: `web/src/features/orders/OrderList.tsx`\n"
            "- Create: `declared/internal/domain/a.go`\n"
            "- Create: `declared/plugin/scripts/pkg/helpers.py`\n", encoding="utf-8")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 1, out)
        self.assertIn("declared/internal/helpers/x.go", out)
        self.assertIn("declared/internal/domain/a.go", out)
        self.assertNotIn("plain/internal/orders/service.go", out)
        self.assertNotIn("declared/plugin/scripts/pkg/helpers.py", out)
        self.assertNotIn("architecture rules off", out)

    def test_plan_prints_architecture_rules_off_when_nothing_is_on(self):
        root = make_project(self.tmp, {"apps": [{"path": "plain", "stack": "go"}], "architecture": False},
                            {"plain/go.mod": f"module {MOD}\n"})
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                             "- Create: `plain/internal/orders/service.go`\n", encoding="utf-8")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "architecture rules off")

    def test_broken_table_exits_2_and_names_the_layer(self):
        # Catches: a table naming an unknown layer silently checking nothing.
        apps = [{"path": "api", "stack": "go",
                 "layers": {"internal/domain": ["internal/store"]}}]
        root = make_project(self.tmp, {"apps": apps}, {"api/.keep": ""})
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 2)
        self.assertIn("internal/store", out)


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
        import omi_lint.entry.check_cli as cli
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
        from omi_lint.shared.adapters import state_store as store
        from omi_lint.shared.domain.violation import Violation
        root = make_project(self.tmp, CFG, {"api/internal/x/y.go": ""})
        v1 = Violation("db-name", "api/migrations/1.sql", 3, "bad", "fix")
        v2 = Violation("db-name", "api/migrations/1.sql", 9, "bad", "fix")
        store.write_baseline(root, [v1.key])
        self.assertEqual(store.filter_new(root, [v2]), ([], 1))

    def test_state_lives_in_omi_state(self):
        # Catches: state written to the legacy folder, or a .gitignore in a workspace that is not shared.
        root = make_project(self.tmp, CFG, {"api/a.go": ""})
        run_main(["--root", str(root), "--write-baseline"])
        self.assertTrue((root / ".omi/state/baseline.json").is_file())
        self.assertFalse((root / ".omi/state/.gitignore").exists())
        self.assertFalse((root / ".omi-skills").exists())

    def test_legacy_project_keeps_legacy_state(self):
        # Catches: a not-yet-migrated workspace losing its baseline.
        root = make_project(self.tmp, CFG, {"api/a.go": ""}, legacy=True)
        run_main(["--root", str(root), "--write-baseline"])
        self.assertTrue((root / ".omi-skills/baseline.json").is_file())
        self.assertFalse((root / ".omi").exists())

    def test_omi_folder_not_scanned(self):
        # Catches: board.db, runs/ and hub/ under .omi reported as layout/naming violations.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "go"}]},
                            {"cmd/app/main.go": "", ".omi/squad/runs/OMI-1/BadName.go": ""})
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)

    def test_summary_counts_per_rule(self):
        # Catches: setup having to count violations itself instead of reading one summary.
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": "", "api/c.go": "", "api/d.go": ""})
        code, out = run_main(["--root", str(root), "--summary", "--warn"])
        lines = out.strip().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "layout: 4")
        self.assertEqual(sum(1 for line in lines if line.startswith("  ")), 3)
        self.assertEqual(lines[-1], "omi-check: 4 new violation(s) (0 in baseline)")

    def test_architecture_off_line_in_text(self):
        # Catches: `check` in text form not ending with the off line when skills.architecture is false.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": False},
                            {"api/a.go": ""})
        code, out = run_lint(["--root", str(root)])
        self.assertEqual(code, 1)
        self.assertEqual(out.rstrip().splitlines()[-1], "architecture: off (skills.architecture)")

    def test_architecture_off_line_in_text_when_clean(self):
        # Catches: the off line being dropped on a clean run, so the reader cannot tell the group is off.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": False},
                            {"api/internal/orders/domain/order.go": "package domain\n",
                             "api/go.mod": "module example.com/shop\n"})
        code, out = run_lint(["--root", str(root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.rstrip().splitlines()[-1], "architecture: off (skills.architecture)")

    def test_architecture_off_in_json(self):
        # Catches: --json not carrying "off": ["architecture"], or carrying it while the group is on.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": False},
                            {"api/a.go": ""})
        code, out = run_lint(["--root", str(root), "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["off"], ["architecture"])
        other = make_project(self.tmp + "/on", {"apps": [{"path": "api", "stack": "go"}], "architecture": True},
                             {"api/a.go": ""})
        code, out = run_lint(["--root", str(other), "--json"])
        self.assertNotIn("off", json.loads(out))
        code, out = run_lint(["--root", str(other)])
        self.assertNotIn("architecture: off", out)

    def test_architecture_off_line_in_summary(self):
        # Catches: --summary dropping the off line, so a summary reader cannot see the group is off.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": False},
                            {"api/a.go": "", "api/b.go": ""})
        code, out = run_lint(["--root", str(root), "--summary", "--warn"])
        self.assertEqual(code, 0)
        self.assertEqual(out.rstrip().splitlines()[-1], "architecture: off (skills.architecture)")


if __name__ == "__main__":
    unittest.main()
