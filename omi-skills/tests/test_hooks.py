"""The SessionStart hook, run as Claude Code runs it: a subprocess with JSON on stdin.

The Stop hook and its tests live in omi-lint (omi-lint/tests/test_hooks.py)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, make_project

HOOKS = PLUGIN / "hooks"
CFG = {
    "apps": [{"path": "api", "stack": "go", "database": "postgres"}, {"path": "web", "stack": "nextjs"}],
    "verify": ["go test ./..."],
}
FILES = {"api/cmd/api/main.go": "", "web/app/page.tsx": ""}
INSTALL = "claude plugin install omi-lint@omi-framework --scope project"


def run_hook(name, root, event, env_extra=None):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), CLAUDE_PLUGIN_ROOT=str(PLUGIN))
    if env_extra:
        env.update(env_extra)
    payload = json.dumps({"hook_event_name": event, "cwd": str(root), "stop_hook_active": False})
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=payload, capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=30)
    return p.returncode, p.stdout


class Hooks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_hooks_json_has_no_stop_hook(self):
        # Catches: the rules checked twice per turn, once by each plugin.
        hooks = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(list(hooks), ["SessionStart"])
        self.assertFalse((HOOKS / "stop.py").exists())

    def test_hooks_silent_without_config(self):
        # Catches: the plugin talking (or blocking) in projects that never opted in.
        root = make_project(self.tmp, None, {"main.go": ""})
        self.assertEqual(run_hook("session_start.py", root, "SessionStart"), (0, ""))

    def test_session_start_renders_core(self):
        # Catches: placeholders left unrendered, missing project facts, or a core over budget.
        root = make_project(self.tmp, CFG, FILES)
        code, out = run_hook("session_start.py", root, "SessionStart")
        self.assertEqual(code, 0)
        self.assertIn("api/ (go, postgres), web/ (nextjs)", out)
        self.assertIn("go test ./...", out)
        # Catches: a check command without --root, which passes as "nothing to check" after a cd,
        # or one still naming the wrapper script instead of the located omi-lint's command.
        self.assertIn(f'omi-lint.py" check --root "{Path(root).as_posix()}"', out)
        self.assertNotIn("omi-check.py", out)
        self.assertNotRegex(out, r"\{(stack|verify|check)\}")
        # Catches: the SOLID/Clean line dropped from every session's always-on core.
        self.assertIn("SOLID and Clean Architecture", out)
        self.assertIn("framework-feedback", out)
        self.assertLessEqual(len(out), 3200)

    def test_session_start_without_omi_lint_still_prints_conventions_with_notice(self):
        # Catches: a missing omi-lint hiding the conventions, or being passed off as a clean check.
        root = make_project(self.tmp, CFG, FILES)
        lonely_skills = Path(self.tmp) / "lonely" / "omi-skills"
        shutil.copytree(PLUGIN, lonely_skills,
                        ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc"))
        lonely_hooks = lonely_skills / "hooks"
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), CLAUDE_PLUGIN_ROOT=str(lonely_skills),
                   OMI_LINT_DIR="")
        payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(root)})
        p = subprocess.run([sys.executable, str(lonely_hooks / "session_start.py")], input=payload,
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        notice = f"omi-skills: omi-lint is not installed, nothing checks the conventions: {INSTALL}"
        self.assertIn(notice, p.stdout)
        self.assertLess(p.stdout.index(notice), p.stdout.index("# omi-skills: project conventions"))
        self.assertIn("api/ (go, postgres), web/ (nextjs)", p.stdout)

    def test_session_start_with_empty_omi_lint_dir_shows_notice(self):
        # Catches: a located folder without scripts/omi-lint.py being named as the check
        # command (a command that does not exist), instead of the not-installed notice.
        root = make_project(self.tmp, CFG, FILES)
        empty_lint = Path(self.tmp) / "empty-lint"
        empty_lint.mkdir()
        code, out = run_hook("session_start.py", root, "SessionStart",
                             env_extra={"OMI_LINT_DIR": str(empty_lint)})
        self.assertEqual(code, 0)
        notice = f"omi-skills: omi-lint is not installed, nothing checks the conventions: {INSTALL}"
        self.assertIn(notice, out)
        self.assertNotIn("empty-lint", out)

    def test_hooks_on_a_project_without_an_app(self):
        # Catches: conventions not loaded before the first app.
        root = make_project(self.tmp, {"apps": [], "architecture": True}, {})
        code, out = run_hook("session_start.py", root, "SessionStart")
        self.assertEqual(code, 0)
        self.assertIn("Project: no app yet", out)

    def test_session_start_shows_declared_layers_after_feature_layout(self):
        # Catches: an app with `layers` told to follow the feature layout that omi-check does not enforce there.
        cfg = {"apps": [{"path": "minibox/src/backend/services/identity", "stack": "go",
                         "layers": {"internal/domain": [], "internal/app": ["internal/domain"],
                                    "internal/store": ["internal/app", "internal/domain"]},
                         "pure_layers": ["internal/domain"]}],
               "verify": ["go test ./..."]}
        root = make_project(self.tmp, cfg, {"minibox/src/backend/services/identity/go.mod": "module x\n"})
        code, out = run_hook("session_start.py", root, "SessionStart")
        self.assertEqual(code, 0)
        feature_line = next(line for line in out.splitlines() if line.startswith("- **Feature-based layout.**"))
        feature_tail = feature_line + "\n"
        expected = (
            "- `minibox/src/backend/services/identity`: laid out by layer; this replaces the feature layout "
            "there. `cmd/` may import every layer.\n"
            "  - `internal/domain`: imports no other layer; no I/O packages\n"
            "  - `internal/app`: may import `internal/domain`\n"
            "  - `internal/store`: may import `internal/app`, `internal/domain`\n")
        self.assertIn(feature_tail + expected, out)
        self.assertNotIn("{layers}", out)

    def test_core_file_has_no_layers_placeholder(self):
        # Catches: the opencode harness reading core.md as it is, with a literal {layers} line.
        core = (PLUGIN / "core" / "core.md").read_text(encoding="utf-8")
        self.assertNotIn("{layers}", core)

    def test_session_start_without_layers_leaves_no_empty_line(self):
        # Catches: a blank placeholder line after the feature-layout bullet when no app declares layers.
        root = make_project(self.tmp, CFG, FILES)
        _, out = run_hook("session_start.py", root, "SessionStart")
        feature_line = next(line for line in out.splitlines() if line.startswith("- **Feature-based layout.**"))
        self.assertIn(feature_line + "\n- **SOLID and Clean Architecture.**", out)

    def test_session_start_without_verify(self):
        # Catches: telling Claude to run a non-command ("none configured") when verify is empty.
        root = make_project(self.tmp, {"apps": CFG["apps"]}, FILES)
        _, out = run_hook("session_start.py", root, "SessionStart")
        self.assertRegex(out, r"Run `python3? [^`]*omi-lint\.py\" check --root \"[^`]+\"`, read the output")
        self.assertNotIn("none configured", out)

    def test_session_start_per_app_verify(self):
        # Catches: per-app test commands run from the workspace root, or a spaced path breaking the cd.
        cfg = {"apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."]},
                        {"path": "my web", "stack": "react", "verify": ["npm test"]}], "verify": ["make lint"]}
        root = make_project(self.tmp, cfg, {"api/cmd/api/main.go": "", "my web/src/App.tsx": ""})
        _, out = run_hook("session_start.py", root, "SessionStart")
        self.assertIn('make lint; cd api && go test ./...; cd "my web" && npm test', out)

    def test_session_start_names_lint_commands_after_verify(self):
        # Catches: a linter moved from `verify` to `lint` vanishing from what Claude is told to run.
        cfg = {"apps": [{"path": "api", "stack": "go", "verify": ["go test ./..."], "lint": ["go vet ./..."]},
                        {"path": "my web", "stack": "react", "lint": [{"run": "npx eslint .", "paths": ["src"]}]}]}
        root = make_project(self.tmp, cfg, {"api/cmd/api/main.go": "", "my web/src/App.tsx": ""})
        _, out = run_hook("session_start.py", root, "SessionStart")
        self.assertIn('cd api && go test ./...; cd api && go vet ./...; cd "my web" && npx eslint .', out)

    def test_session_start_flags_legacy_config(self):
        # Catches: a workspace staying on the legacy file until it silently stops working in 0.6.0.
        root = make_project(self.tmp, CFG, FILES, legacy=True)
        _, out = run_hook("session_start.py", root, "SessionStart")
        self.assertIn("omi-skills: .omi-skills.json is deprecated; run omi_setup.py migrate", out)

    def test_hooks_silent_with_other_modules_only(self):
        # Catches: a squad/board-only settings file making omi-skills talk or block.
        root = make_project(self.tmp, '{"version": 1, "squad": {}}', {"main.go": ""})
        self.assertEqual(run_hook("session_start.py", root, "SessionStart"), (0, ""))

    def test_hooks_json_commands_run_with_only_python3(self):
        # Catches: hooks that call `python`, which macOS and most Linux lack, failing silently.
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("no sh")
        root = make_project(self.tmp, CFG, FILES)
        bin_dir = Path(self.tmp, "bin")
        bin_dir.mkdir()
        shim = bin_dir / "python3"
        shim.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        env = dict(os.environ, PATH=str(bin_dir), CLAUDE_PROJECT_DIR=str(root), CLAUDE_PLUGIN_ROOT=str(PLUGIN))
        hooks = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        command = {event: groups[0]["hooks"][0]["command"] for event, groups in hooks.items()}
        payload = json.dumps({"hook_event_name": "SessionStart", "cwd": str(root)})
        p = subprocess.run([sh, "-c", command["SessionStart"]], input=payload, capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertIn("omi-lint.py", p.stdout)
        self.assertNotIn("omi-check.py", p.stdout)


if __name__ == "__main__":
    unittest.main()
