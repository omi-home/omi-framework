"""omi-check baseline: accept existing violations, report only new ones, rewrite only on --write-baseline."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project, run_main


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

SCOPE_FIX = 'undo the change, or name the path in a "Ruling:" line of the report with the reason'

TASK_KEYS = {"repo": "work", "base": "develop", "files": ["a.py"], "auto_files": [], "allow": [],
             "excused": [], "test_commands": [], "report": "report.md"}


def git(repo, *args):
    result = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(repo), *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result


def make_task_repo(tmp, files=("a.py",), extra_files=None, mode=None):
    """A workspace <tmp>/ws holding a git repo <tmp>/ws/work on branch task/a with `extra_files`
    committed, plus lint.json whose Files are `files`. Returns (ws, task_file, work). No
    .omi/omi-setting.json: the change is still checked."""
    base = Path(tmp)
    ws = base / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    origin = base / "origin.git"
    git(base, "init", "--bare", "-b", "develop", str(origin))
    seed = base / "seed"
    git(base, "clone", "-q", str(origin), str(seed))
    git(seed, "config", "user.email", "t@t")
    git(seed, "config", "user.name", "t")
    (seed / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "base")
    git(seed, "push", "-q", "origin", "develop")
    work = ws / "work"
    git(ws, "clone", "-q", str(origin), str(work))
    git(work, "config", "user.email", "t@t")
    git(work, "config", "user.name", "t")
    git(work, "checkout", "-q", "-B", "task/a", "origin/develop")
    for rel, text in (extra_files or {}).items():
        p = work / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    if extra_files:
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "change")
        git(work, "push", "-q", "origin", "HEAD:task/a")
    task = {**TASK_KEYS, "files": list(files)}
    task_file = ws / "lint.json"
    task_file.write_text(json.dumps(task), encoding="utf-8")
    if mode is not None:
        (ws / ".omi").mkdir(parents=True, exist_ok=True)
        (ws / ".omi/omi-setting.json").write_text(
            json.dumps({"version": 1, "skills": {"apps": [{"path": "work", "stack": "go"}],
                                                  "mode": mode}}), encoding="utf-8")
    return ws, task_file, work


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
        self.assertIn("warning: architecture rules off: layers, flat files and mirrored tests are not checked "
                      "(skills.architecture)", out)
        self.assertNotIn("\narchitecture rules off\n", out)

    def test_plan_prints_architecture_rules_off_when_nothing_is_on(self):
        root = make_project(self.tmp, {"apps": [{"path": "plain", "stack": "go"}], "architecture": False},
                            {"plain/go.mod": f"module {MOD}\n"})
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                             "- Create: `plain/internal/orders/service.go`\n", encoding="utf-8")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "warning: architecture rules off: layers, flat files and mirrored tests "
                                      "are not checked (skills.architecture)")


class PlanVerdict(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def _plan(self, *bullets):
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                             + "\n".join(bullets) + "\n", encoding="utf-8")
        return plan_file

    def test_architecture_off_warning_exits_0(self):
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"}], "architecture": False},
                            {"web/.keep": ""})
        plan_file = self._plan("- Create: `web/src/features/orders/OrderList.tsx`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "warning: architecture rules off: layers, flat files and mirrored tests "
                                      "are not checked (skills.architecture)")

    def test_unregistered_warning_exits_0(self):
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"}], "architecture": True},
                            {"web/.keep": ""})
        plan_file = self._plan("- Create: `newapp/src/a.ts`", "- Create: `newapp/src/b.ts`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "warning: outside every app of skills.apps, not checked: "
                                      "newapp/src/a.ts, newapp/src/b.ts; register the app with the setup skill first")

    def test_name_finding_with_architecture_off_exits_1(self):
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"}], "architecture": False},
                            {"web/.keep": ""})
        plan_file = self._plan("- Create: `web/src/features/orders/components/orderList.tsx`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 1, out)
        self.assertIn("Task 1: web/src/features/orders/components/orderList.tsx: "
                      "'orderList.tsx' is not a PascalCase component (or useHook)", out)
        self.assertIn("warning: architecture rules off: layers, flat files and mirrored tests are not checked "
                      "(skills.architecture)", out)

    def test_path_both_checks_refuse_prints_one_line(self):
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"}], "architecture": True},
                            {"web/.keep": ""})
        plan_file = self._plan("- Create: `web/src/features/orders/orderList.tsx`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 1, out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertIn("Task 1: web/src/features/orders/orderList.tsx: file outside a layer folder: flat", out)
        self.assertNotIn("PascalCase", out)

    def test_no_settings_still_prints_architecture_rules_off(self):
        root = make_project(self.tmp, None, {})
        plan_file = self._plan("- Create: `api/a.go`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "architecture rules off")

    def test_repo_dot_and_dot_slash_count_as_no_repo(self):
        # Catches: a plan for a repo at `.` being prefixed with `./`, so no app matches it.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "nextjs"}], "architecture": True},
                            {".keep": ""})
        plan_file = self._plan("- Create: `src/features/orders/components/OrderList.tsx`")
        for repo in (".", "./", ""):
            with self.subTest(repo=repo):
                code, out = run_main(["--root", str(root), "--plan", str(plan_file), "--repo", repo])
                self.assertEqual(code, 0, out)
                self.assertEqual(out.strip(), "")

    def test_a_named_path_does_not_hide_a_folder_finding_on_the_next_path(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": True},
                            {"api/go.mod": f"module {MOD}\n"})
        plan_file = self._plan("- Create: `api/internal/orders/domain/Bad_Folder/a.go`",
                               "- Create: `api/internal/orders/domain/Bad_Folder/b.go` (no test: types only)")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 1, out)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 2, out)
        self.assertIn("module without its mirrored test (expected "
                      "api/internal/orders/domain/Bad_Folder/a_test.go): mirror", lines[0])
        self.assertEqual(lines[1], "Task 1: api/internal/orders/domain/Bad_Folder/b.go: "
                         "folder 'Bad_Folder' is not a Go package name (lowercase, no _ ) → "
                         "rename to badfolder")

    def test_architecture_off_with_only_a_database_app_prints_no_warning(self):
        root = make_project(self.tmp, {"apps": [{"path": "db", "stack": "database",
                                                "database": "postgres"}], "architecture": False},
                            {"db/.keep": ""})
        plan_file = self._plan("- Create: `db/public/tables/a.sql`")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "")

    def test_architecture_off_with_only_declared_layers_prints_no_warning(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go",
                                                "layers": {"internal/domain": []}}], "architecture": False},
                            {"api/go.mod": f"module {MOD}\n"})
        plan_file = self._plan("- Create: `api/internal/domain/a.go` (no test: wiring only)")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "")

    def test_broken_table_exits_2_and_names_the_layer(self):
        # Catches: a table naming an unknown layer silently checking nothing.
        apps = [{"path": "api", "stack": "go",
                 "layers": {"internal/domain": ["internal/store"]}}]
        root = make_project(self.tmp, {"apps": apps}, {"api/.keep": ""})
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 2)
        self.assertIn("internal/store", out)

    def test_tasks_takes_a_sub_task(self):
        # Catches: `--tasks 5.1` not naming a sub-task, or a finding of 5.1 leaking into `--tasks 5`.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": True},
                            {"api/go.mod": f"module {MOD}\n"})
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text(
            "# Plan\n\n### Task 5: Group\n\n**Files:**\n- Create: `api/a.go`\n\n"
            "### Task 5.1: Part\n\n**Files:**\n- Create: `api/b.go`\n\n"
            "### Task 6: Next\n\n**Files:**\n"
            "- Create: `api/internal/orders/domain/order.go` (no test: types)\n", encoding="utf-8")
        code, out = run_main(["--root", str(root), "--plan", str(plan_file), "--tasks", "5"])
        self.assertEqual(code, 0, out)
        for tasks in ("5.1", "5,5.1,6"):
            with self.subTest(tasks=tasks):
                code, out = run_main(["--root", str(root), "--plan", str(plan_file), "--tasks", tasks])
                self.assertEqual(code, 1, out)
                self.assertEqual(len(out.strip().splitlines()), 1, out)
                self.assertIn("Task 5.1: api/b.go: outside the feature layout", out)
        for bad in ("x", "5.x", "5.1.2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run_main(["--root", str(root), "--plan", str(plan_file), "--tasks", bad])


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


class TaskMode(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_task_json_keys(self):
        # Catches: --json with --task missing the change keys, or `mode` not naming skills.mode.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"})
        code, out = run_lint(["--root", str(ws), "--task", str(task_file), "--json"])
        self.assertEqual(code, 1, out)
        payload = json.loads(out)
        self.assertTrue({"new", "baselined", "change", "auto_scope", "mode", "unproven"} <= set(payload))
        self.assertEqual(payload["unproven"], [])
        self.assertEqual(payload["mode"], "block")
        self.assertEqual(payload["auto_scope"], [])
        self.assertEqual(payload["change"][0]["rule"], "scope")
        self.assertEqual(payload["change"][0]["path"], "b.py")

    def test_without_task_the_json_is_unchanged(self):
        # Catches: the change keys leaking into a plain check's JSON.
        root = make_project(self.tmp, CFG, {"api/a.go": ""})
        code, out = run_lint(["--root", str(root), "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(set(json.loads(out)), {"new", "baselined", "off"})

    def test_task_with_plan_is_refused(self):
        # Catches: --task combined with --plan/--write-baseline/--summary doing one of them.
        ws, task_file, _ = make_task_repo(self.tmp)
        for extra in (["--plan", "x.md"], ["--write-baseline"], ["--summary"]):
            code, out = run_lint(["--root", str(ws), "--task", str(task_file), *extra])
            self.assertEqual(code, 2, extra)

    def test_mode_warn_still_blocks_a_change_violation(self):
        # Catches: skills.mode warn letting a change violation pass, or the tree's verdict replacing it.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"}, mode="warn")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 1, out)
        ws2, task2, _ = make_task_repo(str(Path(self.tmp) / "two"),
                                       extra_files={"a.py": "x = 2\n"}, mode="warn")
        code, out = run_main(["--root", str(ws2), "--task", str(task2)])
        self.assertEqual(code, 0, out)
        self.assertIn("the change is OK", out)

    def test_missing_task_file_exits_2(self):
        # Catches: an unreadable lint.json reported as a clean change.
        ws, task_file, _ = make_task_repo(self.tmp)
        code, out = run_main(["--root", str(ws), "--task", str(ws / "nope.json")])
        self.assertEqual(code, 2, out)

    def test_malformed_task_file_exits_2(self):
        # Catches: a lint.json that is not valid JSON being judged as a clean change.
        ws, task_file, _ = make_task_repo(self.tmp)
        task_file.write_text("{", encoding="utf-8")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 2, out)

    def test_unknown_base_exits_2(self):
        # Catches: a base branch origin does not have silently judging nothing.
        ws, task_file, _ = make_task_repo(self.tmp)
        task_file.write_text(json.dumps({**TASK_KEYS, "base": "no-such-branch"}), encoding="utf-8")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 2, out)

    def test_non_utf8_task_file_exits_2_without_traceback(self):
        # Catches: a lint.json that is not UTF-8 ending in a traceback instead of one stderr line.
        ws, task_file, _ = make_task_repo(self.tmp)
        task_file.write_bytes(b"\xff\xfe{}")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 2)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertNotIn("Traceback", out)

    def test_missing_report_turns_proof_off(self):
        # Catches: a report file that is not there being an error instead of turning proof off.
        ws, task_file, _ = make_task_repo(self.tmp)
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(ws / "absent.md")}), encoding="utf-8")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 0, out)
        self.assertIn("the change is OK", out)

    def test_report_that_is_a_folder_exits_2(self):
        # Catches: an unreadable report (a folder) silently turning the proof rule off.
        ws, task_file, _ = make_task_repo(self.tmp)
        folder = ws / "reportdir"
        folder.mkdir()
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(folder)}), encoding="utf-8")
        code, out = run_lint(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 2, out)
        self.assertIn(f"omi-lint: cannot read report {folder}:", out)
        self.assertNotIn("Traceback", out)

    def test_non_utf8_report_exits_2(self):
        # Catches: a report that is not UTF-8 silently turning the proof rule off.
        ws, task_file, _ = make_task_repo(self.tmp)
        report = ws / "report.md"
        report.write_bytes(b"\xff\xfeProof:")
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(report)}), encoding="utf-8")
        code, out = run_lint(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 2, out)
        self.assertIn(f"omi-lint: cannot read report {report}:", out)
        self.assertNotIn("Traceback", out)

    def test_untracked_file_stderr_line(self):
        # Catches: an untracked file vanishing, or being judged as if committed.
        ws, task_file, work = make_task_repo(self.tmp)
        (work / "u.py").write_text("x = 9\n", encoding="utf-8")
        code, out = run_main(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 0, out)
        self.assertIn("omi-lint: 1 uncommitted file(s) not checked: commit first", out)


class TaskRulings(unittest.TestCase):
    """A `Ruling:` line of the report: an excused file outside Files and an excused lost comment."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def _run(self, ws, task_file, report, *extra):
        (ws / "report.md").write_text(report, encoding="utf-8")
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(ws / "report.md")}), encoding="utf-8")
        return run_lint(["--root", str(ws), "--task", str(task_file), *extra])

    def test_excused_scope_exits_0_and_stays_in_change(self):
        # Catches: a file the report explains still exiting 1, or dropped from `change`, so the gate would
        # no longer stop for main.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"})
        code, out = self._run(ws, task_file, "Rulings: Ruling: b.py the helper lives there\n", "--json")
        self.assertEqual(code, 0, out)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual([(v["rule"], v["path"]) for v in payload["change"]], [("scope", "b.py")])
        self.assertEqual([(v["rule"], v["path"]) for v in payload["ruled"]], [("scope", "b.py")])
        self.assertNotIn("scope", [c["group"] for c in payload["clean"]])
        code, out = self._run(ws, task_file, "Rulings: Ruling: b.py the helper lives there\n")
        self.assertEqual(code, 0, out)
        self.assertIn("b.py: [scope] is outside the task's Files → " + SCOPE_FIX + " (explained by a Ruling line)\n",
                      out)

    def test_scope_without_a_ruling_exits_1(self):
        # Catches: any report, or a ruling with no reason, excusing the file.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"})
        for report in ("Rulings: none\n", "Ruling: b.py\n"):
            with self.subTest(report=report):
                code, out = self._run(ws, task_file, report, "--json")
                self.assertEqual(code, 1, out)
                self.assertEqual(json.loads(out.strip().splitlines()[-1])["ruled"], [])

    def test_excused_comment_exits_0_and_leaves_change(self):
        # Catches: a removed comment the report explains still refusing, or kept in `change` for an older
        # squad to refuse.
        ws, task_file, work = make_task_repo(self.tmp, extra_files={"a.py": "# a note\nx = 1\n"})
        git(work, "push", "-q", "origin", "HEAD:develop")
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")
        git(work, "commit", "-q", "-am", "drop the note")
        code, out = self._run(ws, task_file, "Ruling: comment a.py the note named the old limit\n", "--json")
        self.assertEqual(code, 0, out)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(payload["change"], [])
        self.assertEqual([(v["rule"], v["path"]) for v in payload["ruled"]], [("lost-comments", "a.py")])
        self.assertNotIn("losses", [c["group"] for c in payload["clean"]])
        code, out = self._run(ws, task_file, "Rulings: none\n")
        self.assertEqual(code, 1, out)
        self.assertIn("[lost-comments]", out)

    def _test_only_change(self):
        """A branch that only changes tests/test_a.py, on a develop holding it and pkg/b.py; Files names it."""
        ws, task_file, work = make_task_repo(self.tmp, extra_files={
            "tests/test_a.py": "def test_one():\n    pass\n", "pkg/b.py": "x = 1\n"})
        git(work, "push", "-q", "origin", "HEAD:develop")
        (work / "tests/test_a.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
        git(work, "commit", "-q", "-am", "test")

        def run(report):
            (ws / "report.md").write_text(report, encoding="utf-8")
            task_file.write_text(json.dumps({**TASK_KEYS, "files": ["tests/test_a.py"],
                                             "report": str(ws / "report.md")}), encoding="utf-8")
            return run_lint(["--root", str(ws), "--task", str(task_file)])
        return ws, run

    def test_proof_path_outside_the_repo_is_refused_not_an_error(self):
        # Catches: an absolute, `../` or repo-folder-only proof path reaching git, which fails ("outside
        # repository" or an empty pathspec) and makes the check exit 2, so the task stops for main instead
        # of the engineer fixing the line.
        ws, run = self._test_only_change()
        self.assertEqual(run("Proof: pkg/b.py:1 removed -> test_one failed\n"), (0, "omi-lint: the change is OK\n"
                                                                                   "linters: off\n"))
        for path in (f"{ws}/work/pkg/b.py", "/etc/hostname", "C:/work/pkg/b.py", "C:\\work\\pkg\\b.py",
                     "../pkg/b.py", "..\\pkg\\b.py", "work/"):
            with self.subTest(path=path):
                code, out = run(f"Proof: {path}:1 removed -> test_one failed\n")
                self.assertEqual(code, 1, out)
                self.assertIn(f"names {path}, which this change does not touch; paths are relative to the repo "
                              "root", out)

    def test_proof_naming_a_folder_is_refused(self):
        # Catches: `git show HEAD:<folder>` printing a listing that passes as a file's text.
        _, run = self._test_only_change()
        code, out = run("Proof: pkg:1 removed -> test_one failed\n")
        self.assertEqual(code, 1, out)
        self.assertIn("names pkg, which this change does not touch", out)

    def test_omi_check_ignores_rulings(self):
        # Catches: omi-check.py, which never reads the report, gaining the `ruled` key.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"})
        (ws / "report.md").write_text("Ruling: b.py the helper lives there\n", encoding="utf-8")
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(ws / "report.md")}), encoding="utf-8")
        done = lint_process("--root", str(ws), "--task", str(task_file), "--json", script="omi-check.py")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertNotIn("ruled", json.loads(done.stdout))


def lint_workspace(tmp, command, **app):
    """A task repo changing a.py, in a workspace whose app `work` has `command` as its linter."""
    ws, task_file, work = make_task_repo(tmp, extra_files={"a.py": "x = 2\n"})
    skills = {"apps": [{"path": "work", "stack": "plugin", "lint": [command], **app}]}
    make_project(ws, skills, {"work/probe.py": "import sys\nprint('LINTER SAYS')\nsys.exit(1)\n"})
    return ws, task_file, work


PROBE = f'"{sys.executable}" probe.py'


def lint_process(*argv, script="omi-lint.py"):
    command = [sys.executable, str(SCRIPTS / script)]
    if script == "omi-lint.py":
        command.append("check")
    return subprocess.run([*command, *argv], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=60)


class TaskGroups(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def groups(self, ws, task_file):
        code, out = run_lint(["--root", str(ws), "--task", str(task_file), "--json"])
        payload = json.loads(out.strip().splitlines()[-1])  # stderr lines come first
        return [c["group"] for c in payload["clean"]], payload.get("off", [])

    def set_task(self, task_file, **values):
        task_file.write_text(json.dumps({**TASK_KEYS, **values}), encoding="utf-8")

    def test_task_json_names_clean_and_off_groups(self):
        # Catches: a group reported clean when it did not run, or one with a violation reported clean.
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"b.py": "y = 2\n"})
        self.set_task(task_file, report=str(ws / "absent.md"))
        self.assertEqual(self.groups(ws, task_file), (["losses", "tests"], ["proof", "linters"]))
        make_project(ws, {"apps": [{"path": "work", "stack": "plugin"}], "architecture": True}, {})
        (ws / "report.md").write_text("Proof: none (nothing new)\n", encoding="utf-8")
        self.set_task(task_file, files=["b.py"], report=str(ws / "report.md"))
        self.assertEqual(self.groups(ws, task_file),
                         (["architecture", "layout", "scope", "losses", "tests", "proof"], ["linters"]))

    def test_database_runs_only_with_a_database_and_a_tree_violation_is_not_clean(self):
        ws, task_file, _ = make_task_repo(self.tmp)
        make_project(ws, {"apps": [{"path": "work", "stack": "go", "database": "postgres"}]},
                     {"work/Bad.go": ""})
        clean, off = self.groups(ws, task_file)
        self.assertIn("database", clean)
        self.assertNotIn("layout", clean)
        self.assertNotIn("architecture", clean)
        self.assertIn("architecture", off)

    def test_allow_takes_losses_and_tests_out_of_both_lists(self):
        ws, task_file, _ = make_task_repo(self.tmp)
        for allow, gone in ((["comments"], {"losses"}), (["tests"], {"losses", "tests"})):
            self.set_task(task_file, allow=allow)
            clean, off = self.groups(ws, task_file)
            self.assertEqual({"losses", "tests"} - set(clean), gone, allow)
            self.assertFalse(gone & set(off), allow)

    def test_allowed_proof_is_in_neither_list_and_a_missing_report_is_off(self):
        # Catches: an allowed proof rule named off or clean, or a missing report not named at all.
        ws, task_file, _ = make_task_repo(self.tmp)
        for report in (str(task_file), str(ws / "absent.md")):
            with self.subTest(report=report):
                self.set_task(task_file, allow=["proof"], report=report)
                clean, off = self.groups(ws, task_file)
                self.assertNotIn("proof", clean)
                self.assertNotIn("proof", off)
        self.set_task(task_file, report=str(ws / "absent.md"))
        clean, off = self.groups(ws, task_file)
        self.assertNotIn("proof", clean)
        self.assertIn("proof", off)

    def test_architecture_is_clean_only_where_it_ran(self):
        # Catches: architecture reported clean for a stack it has no rule for, or for an untouched app.
        apps = [{"path": "work/py", "stack": "python"}, {"path": "work/net", "stack": "dotnet"},
                {"path": "work/ts", "stack": "typescript"},
                {"path": "work/db", "stack": "database", "database": "postgres"}]
        cases = ((["py/n.md"], True, False), (["net/n.md"], False, True), (["py/n.md", "net/n.md"], False, True),
                 (["n.md"], False, False), (["db/n.md"], False, False), (["db/n.md", "py/n.md"], True, False),
                 (["ts/n.md"], True, False))
        for number, (changed, ran, is_off) in enumerate(cases):
            with self.subTest(changed=changed):
                ws, task_file, _ = make_task_repo(f"{self.tmp}/{number}", extra_files=dict.fromkeys(changed, "x\n"))
                make_project(ws, {"apps": apps, "architecture": True}, dict.fromkeys(
                    (f"work/{name}/.keep" for name in ("py", "net", "ts", "db")), ""))
                clean, off = self.groups(ws, task_file)
                self.assertEqual(("architecture" in clean, "architecture" in off), (ran, is_off))
                _, out = run_lint(["--root", str(ws), "--task", str(task_file)])
                self.assertEqual("architecture: off" in out.splitlines(), is_off, out)
                self.assertNotIn("skills.architecture", out)

    def test_omi_check_never_judges_the_report(self):
        # Catches: omi-check.py refusing a Proof line, which it did not judge before the rule.
        ws, task_file, _ = make_task_repo(self.tmp)
        (ws / "report.md").write_text("Proof: tests pass\n", encoding="utf-8")
        self.set_task(task_file, report=str(ws / "report.md"))
        argv = ("--root", str(ws), "--task", str(task_file))
        self.assertIn("[proof]", lint_process(*argv).stdout)
        done = lint_process(*argv, script="omi-check.py")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("[proof]", done.stdout)

    def test_text_names_proof_and_linters_off(self):
        ws, task_file, _ = make_task_repo(self.tmp)
        code, out = run_lint(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip().splitlines()[-2:], ["proof: off", "linters: off"])

    def test_json_is_valid_when_a_linter_prints(self):
        ws, task_file, _ = lint_workspace(self.tmp, PROBE)
        done = lint_process("--root", str(ws), "--task", str(task_file), "--json")
        self.assertEqual(done.returncode, 1, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual([(v["rule"], v["path"]) for v in payload["change"]], [("linters", "work")])
        self.assertNotIn("linters", [c["group"] for c in payload["clean"]])
        self.assertNotIn("linters", payload.get("off", []))
        self.assertIn("LINTER SAYS", done.stderr)

    def test_linters_run_with_other_violations_and_block_in_warn_mode(self):
        ws, task_file, _ = lint_workspace(self.tmp, PROBE)
        self.set_task(task_file, files=[])
        settings = ws / ".omi/omi-setting.json"
        data = json.loads(settings.read_text(encoding="utf-8"))
        data["skills"]["mode"] = "warn"
        settings.write_text(json.dumps(data), encoding="utf-8")
        done = lint_process("--root", str(ws), "--task", str(task_file), "--warn", "--json")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual([v["rule"] for v in json.loads(done.stdout)["change"]], ["scope", "linters"])

    def test_without_task_no_linter_runs(self):
        # Catches: a plain check, or the old omi-check.py with --task, running a project's command.
        ws, task_file, _ = lint_workspace(self.tmp, PROBE)
        for argv, script in ((["--root", str(ws)], "omi-lint.py"),
                             (["--root", str(ws), "--task", str(task_file)], "omi-check.py")):
            done = lint_process(*argv, script=script)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertNotIn("LINTER SAYS", done.stdout + done.stderr)
            self.assertNotIn("linters", done.stdout)
        done = lint_process("--root", str(ws), "--task", str(task_file), "--json", script="omi-check.py")
        self.assertNotIn("clean", json.loads(done.stdout))


GUARD = ("# note\n"
         "def f(x):\n"
         "    if x < 0:\n"
         "        raise ValueError(x)\n"
         "    return x\n")
UNPROVEN_FIX = "prove it, or say in the report why it needs no proof"


class TaskUnprovenBranches(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def _setup(self):
        ws, task_file, _ = make_task_repo(self.tmp, extra_files={"a.py": GUARD})
        (ws / "report.md").write_text("Proof: none (no proof needed)\n", encoding="utf-8")
        task_file.write_text(json.dumps({**TASK_KEYS, "report": str(ws / "report.md")}), encoding="utf-8")
        return ws, task_file

    def test_unproven_branch_is_in_json_not_refused(self):
        # Catches: a new unproven branch blocking the change, or missing from `"unproven"`.
        ws, task_file = self._setup()
        code, out = run_lint(["--root", str(ws), "--task", str(task_file), "--json"])
        self.assertEqual(code, 0, out)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(payload["change"], [])
        self.assertEqual(payload["unproven"], [
            {"rule": "unproven-branch", "path": "a.py", "line": 3,
             "problem": "new refusal branch has no Proof line", "fix": UNPROVEN_FIX}])

    def test_text_form_ends_with_not_refused(self):
        # Catches: the unproven branch printed as a refusal or not printed at all.
        ws, task_file = self._setup()
        code, out = run_lint(["--root", str(ws), "--task", str(task_file)])
        self.assertEqual(code, 0, out)
        self.assertIn("omi-lint: the change is OK", out)
        self.assertEqual(out.rstrip().splitlines()[-1],
                         f"a.py:3: [unproven-branch] new refusal branch has no Proof line → "
                         f"{UNPROVEN_FIX} (not refused)")

    def test_omi_check_prints_no_unproven(self):
        # Catches: the old script printing or carrying the new uncounted report.
        ws, task_file = self._setup()
        argv = ("--root", str(ws), "--task", str(task_file))
        for extra in ([], ["--json"]):
            with self.subTest(extra=extra):
                done = lint_process(*argv, *extra, script="omi-check.py")
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn("unproven", done.stdout)
                self.assertNotIn("(not refused)", done.stdout)


if __name__ == "__main__":
    unittest.main()
