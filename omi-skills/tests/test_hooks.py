"""SessionStart and Stop hooks, run as Claude Code runs them: a subprocess with JSON on stdin."""
import json
import os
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


def run_hook(name, root, event):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), CLAUDE_PLUGIN_ROOT=str(PLUGIN))
    payload = json.dumps({"hook_event_name": event, "cwd": str(root), "stop_hook_active": False})
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=payload, capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=30)
    return p.returncode, p.stdout


def stop(root):
    code, out = run_hook("stop.py", root, "Stop")
    return code, (json.loads(out) if out.strip() else None)


class Hooks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_hooks_silent_without_config(self):
        # Catches: the plugin talking (or blocking) in projects that never opted in.
        root = make_project(self.tmp, None, {"main.go": ""})
        self.assertEqual(run_hook("session_start.py", root, "SessionStart"), (0, ""))
        self.assertEqual(run_hook("stop.py", root, "Stop"), (0, ""))

    def test_session_start_renders_core(self):
        # Catches: placeholders left unrendered, missing project facts, or a core over budget.
        root = make_project(self.tmp, CFG, FILES)
        code, out = run_hook("session_start.py", root, "SessionStart")
        self.assertEqual(code, 0)
        self.assertIn("api/ (go, postgres), web/ (nextjs)", out)
        self.assertIn("go test ./...", out)
        # Catches: a check command without --root, which passes as "nothing to check" after a cd.
        self.assertIn(f'omi-check.py" --root "{Path(root).as_posix()}"', out)
        self.assertNotRegex(out, r"\{(stack|verify|check)\}")
        self.assertLessEqual(len(out), 3200)

    def test_session_start_without_verify(self):
        # Catches: telling Claude to run a non-command ("none configured") when verify is empty.
        root = make_project(self.tmp, {"apps": CFG["apps"]}, FILES)
        _, out = run_hook("session_start.py", root, "SessionStart")
        self.assertRegex(out, r"Run `python [^`]*omi-check\.py\" --root \"[^`]+\"`, read the output")
        self.assertNotIn("none configured", out)

    def test_stop_passes_clean_project(self):
        # Catches: a clean project being blocked or nagged.
        root = make_project(self.tmp, CFG, FILES)
        self.assertEqual(stop(root), (0, None))

    def test_stop_blocks_once_per_fingerprint(self):
        # Catches: an endless block loop when a violation cannot be fixed, and new ones slipping by.
        root = make_project(self.tmp, CFG, FILES)
        (root / "api/helpers.go").write_text("", encoding="utf-8")
        code, out = stop(root)
        self.assertEqual(code, 0)
        self.assertEqual(out["decision"], "block")
        self.assertIn("api/helpers.go: [layout]", out["reason"])
        code, out = stop(root)
        self.assertNotIn("decision", out)
        self.assertIn("systemMessage", out)
        (root / "api/more.go").write_text("", encoding="utf-8")
        self.assertEqual(stop(root)[1]["decision"], "block")
        (root / "api/helpers.go").unlink()
        (root / "api/more.go").unlink()
        self.assertEqual(stop(root), (0, None))
        self.assertFalse((root / ".omi-skills" / "stop-guard").exists())

    def test_stop_warn_mode(self):
        # Catches: warn mode still blocking legacy projects mid-migration.
        root = make_project(self.tmp, dict(CFG, mode="warn"), dict(FILES, **{"api/helpers.go": ""}))
        code, out = stop(root)
        self.assertNotIn("decision", out)
        self.assertIn("1 warning", out["systemMessage"])

    def test_stop_config_error_does_not_block(self):
        # Catches: a typo in .omi-skills.json locking every turn.
        root = make_project(self.tmp, "{broken", FILES)
        code, out = stop(root)
        self.assertEqual(code, 0)
        self.assertNotIn("decision", out)
        self.assertIn(".omi-skills.json", out["systemMessage"])


if __name__ == "__main__":
    unittest.main()
