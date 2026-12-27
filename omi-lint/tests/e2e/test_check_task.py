"""`omi-lint.py check --task`: judges the branch's change against lint.json, end to end on a real repo."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

PLUGIN = Path(__file__).resolve().parent.parent.parent
LINT = PLUGIN / "scripts" / "omi-lint.py"


def git(repo, *args):
    result = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(repo), *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result


def run_lint(root, task_file):
    result = subprocess.run([sys.executable, str(LINT), "check", "--root", str(root),
                             "--task", str(task_file)], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    return result.returncode, result.stdout, result.stderr


class CheckTask(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ws = self.dir / "ws"
        self.origin = self.dir / "origin.git"
        git(self.dir, "init", "--bare", "-b", "develop", str(self.origin))
        seed = self.dir / "seed"
        git(self.dir, "clone", "-q", str(self.origin), str(seed))
        git(seed, "config", "user.email", "t@t")
        git(seed, "config", "user.name", "t")
        (seed / "a.py").write_text("x = 1\n", encoding="utf-8")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "base")
        git(seed, "push", "-q", "origin", "develop")
        self.work = self.ws / "work"
        self.ws.mkdir(parents=True, exist_ok=True)
        git(self.ws, "clone", "-q", str(self.origin), str(self.work))
        git(self.work, "config", "user.email", "t@t")
        git(self.work, "config", "user.name", "t")
        git(self.work, "checkout", "-q", "-B", "task/a", "origin/develop")
        (self.work / "b.py").write_text("y = 2\n", encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "outside files")
        git(self.work, "push", "-q", "origin", "HEAD:task/a")
        self.task_file = self.ws / "lint.json"
        self.task_file.write_text(json.dumps({
            "repo": "work", "base": "develop", "files": ["a.py"], "auto_files": [], "allow": [],
            "excused": [], "test_commands": [], "report": "report.md"}), encoding="utf-8")
        self.report = self.ws / "report.md"
        task_data = json.loads(self.task_file.read_text(encoding="utf-8"))
        task_data["report"] = str(self.report)
        self.task_file.write_text(json.dumps(task_data), encoding="utf-8")

    def test_scope_violation_exits_1_then_revert_exits_0(self):
        # Catches: a change outside Files passing, or a clean change still refused after the revert.
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 1, out + err)
        self.assertIn("b.py: [scope] is outside the task's Files", out)
        self.assertIn("omi-lint: 1 violation(s) in the change", out)
        git(self.work, "revert", "--no-edit", "HEAD")
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 0, out + err)
        self.assertIn("omi-lint: the change is OK", out)
        self.assertNotIn("[scope]", out)

    def test_proof_naming_a_ghost_test_exits_1_then_real_test_exits_0(self):
        # Catches: a report naming a test that does not exist passing, or the real test refused.
        # The branch already touches b.py (outside Files, so that line is expected too); the
        # second half widens Files so only a proof break can block it.
        self.report.write_text("Proof: b.py:1 made the change -> test_ghost failed\n", encoding="utf-8")
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 1, out + err)
        self.assertIn("report.md:1: [proof] names the test test_ghost, which does not exist", out)
        (self.work / "tests").mkdir(exist_ok=True)
        (self.work / "tests/test_real.py").write_text("def test_real():\n    pass\n", encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "add real test")
        git(self.work, "push", "-q", "origin", "HEAD:task/a")
        task_data = json.loads(self.task_file.read_text(encoding="utf-8"))
        task_data["files"] = ["a.py", "b.py", "tests/"]
        task_data["test_commands"] = [{"app": "", "command": "pytest tests"}]
        self.task_file.write_text(json.dumps(task_data), encoding="utf-8")
        self.report.write_text("Proof: b.py:1 made the change -> test_real failed\n", encoding="utf-8")
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("[proof]", out)

    def test_lint_command_of_an_app_runs_only_when_the_change_touches_it(self):
        # Catches: a project's linter fault passing the gate, or an untouched app's linter blocking it.
        for folder in ("work", "work/api"):
            (self.ws / folder).mkdir(exist_ok=True)
        (self.ws / ".omi").mkdir()

        def settings(path):
            apps = [{"path": path, "stack": "plugin", "lint": ["exit 1"]}]
            (self.ws / ".omi/omi-setting.json").write_text(
                json.dumps({"version": 1, "skills": {"apps": apps}}), encoding="utf-8")

        git(self.work, "revert", "--no-edit", "HEAD")
        (self.work / "a.py").write_text("x = 2\n", encoding="utf-8")
        git(self.work, "commit", "-qam", "change the root")
        settings("work/api")
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 0, out + err)
        self.assertIn("linters: off", out)
        settings("work")
        code, out, err = run_lint(self.ws, self.task_file)
        self.assertEqual(code, 1, out + err)
        self.assertIn("work: [linters] `exit 1` exited 1 → run it in work and fix what it reports", out)

    def test_two_clones_of_the_same_commit_print_the_same_text(self):
        # Catches: output depending on the clone's absolute path.
        other_ws = self.dir / "ws2"
        other_ws.mkdir(parents=True)
        other = other_ws / "work"
        git(other_ws, "clone", "-q", str(self.origin), str(other))
        git(other, "config", "user.email", "t@t")
        git(other, "config", "user.name", "t")
        git(other, "checkout", "-q", "task/a")
        other_task = other_ws / "lint.json"
        other_task.write_text(self.task_file.read_text(encoding="utf-8"), encoding="utf-8")
        code1, out1, err1 = run_lint(self.ws, self.task_file)
        code2, out2, err2 = run_lint(other_ws, other_task)
        self.assertEqual(code1, code2)
        self.assertEqual(out1, out2)
        self.assertEqual(err1, err2)


if __name__ == "__main__":
    unittest.main()
