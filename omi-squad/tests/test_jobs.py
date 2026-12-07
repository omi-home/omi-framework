"""slot_job.py and gate_job.py on real git repos: the same scripts run inside the containers."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, git, make_repo

JOBS = PLUGIN / "scripts" / "jobs"


def job(name, *args, env=None):
    """Run a job; return (exit code, parsed JSON stdout)."""
    result = subprocess.run([sys.executable, str(JOBS / f"{name}.py"), *map(str, args)], capture_output=True,
                            text=True, env={**os.environ, **(env or {})})
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise AssertionError(f"{name} {args}: no JSON\nstdout: {result.stdout}\nstderr: {result.stderr}")
    return result.returncode, data


def commit(repo, files, message):
    for name, text in files.items():
        (Path(repo) / name).parent.mkdir(parents=True, exist_ok=True)
        (Path(repo) / name).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


class Jobs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        host = make_repo(self.tmp / "host", {"a.txt": "a\n", "b.txt": "b\n", "go.sum": "base\n"})
        self.hub = self.tmp / "hub.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(host), str(self.hub)], check=True)
        self.develop0 = git(self.hub, "rev-parse", "develop")

    def tearDown(self):
        self._tmp.cleanup()

    def clone(self, name):
        """A slot clone (as in a container) with a git identity."""
        path = self.tmp / name
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", f"task/{name}")
        self.assertEqual(code, 0, data)
        git(path, "config", "user.name", "eng")
        git(path, "config", "user.email", "eng@localhost")
        return path, data

    def task_commit(self, name, files):
        """A task branch on the hub with one commit changing `files`."""
        path, _ = self.clone(name)
        commit(path, files, f"feat: {name}")
        code, data = job("slot_job", "finish", "--repo", path, "--branch", f"task/{name}", "--message", "chore: x")
        self.assertEqual(code, 0, data)
        return path

    def gate(self, *args, env=None):
        gate = self.tmp / "gate"
        if not (gate / ".git").exists():
            self.assertEqual(job("slot_job", "prepare", "--repo", gate, "--hub", self.hub, "--branch",
                                 "task/gate-init")[0], 0)
            git(gate, "config", "user.name", "gate")
            git(gate, "config", "user.email", "gate@localhost")
        return job("gate_job", args[0], "--repo", gate, *args[1:], env=env)

    def test_prepare_creates_then_resumes(self):
        path, data = self.clone("OMI-1")
        self.assertTrue(data["created"])
        self.assertEqual(data["base_sha"], self.develop0)
        commit(path, {"a.txt": "changed\n"}, "feat: one")
        _, fin = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: x")
        other = self.tmp / "other-slot"
        code, again = job("slot_job", "prepare", "--repo", other, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual(code, 0, again)
        self.assertFalse(again["created"])
        self.assertEqual(again["head_sha"], fin["head_sha"])
        self.assertEqual(git(other, "branch", "--show-current"), "task/OMI-1")

    def test_finish_commits_leftovers(self):
        path, _ = self.clone("OMI-1")
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        code, data = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: left")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["committed_leftovers"])
        self.assertEqual(data["files"], ["new.txt"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), data["head_sha"])

    def test_finish_nothing_left(self):
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "y\n"}, "feat: y")
        _, data = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: left")
        self.assertFalse(data["committed_leftovers"])
        self.assertEqual(data["files"], ["a.txt"])

    def test_reset_cleans_slot(self):
        path, _ = self.clone("OMI-1")
        (path / "junk.txt").write_text("x", encoding="utf-8")
        code, _ = job("slot_job", "reset", "--repo", path, "--delete", "task/OMI-1")
        self.assertEqual(code, 0)
        self.assertEqual(git(path, "branch", "--show-current"), "develop")
        self.assertEqual(git(path, "status", "--porcelain"), "")
        self.assertNotIn("task/OMI-1", git(path, "branch"))

    def test_scope_outside(self):
        # Review Focus 4: a file outside Files fails the gate, whatever the tests say.
        self.task_commit("OMI-1", {"a.txt": "1\n", "b.txt": "2\n"})
        code, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual(code, 0)
        self.assertEqual(data, {"ok": False, "outside": ["b.txt"]})
        _, ok = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt", "b.txt")
        self.assertTrue(ok["ok"])

    def test_scope_folder_entry(self):
        self.task_commit("OMI-1", {"a/fixtures/x.jsonl": "1\n", "a/other.py": "2\n"})
        _, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a/fixtures/")
        self.assertEqual(data, {"ok": False, "outside": ["a/other.py"]})
        _, ok = self.gate("scope", "--branch", "task/OMI-1", "--files", "a/fixtures/", "a/other.py")
        self.assertTrue(ok["ok"])

    def test_rebase_noop_and_linear(self):
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertTrue(data["noop"])
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertTrue(data["ok"]); self.assertFalse(data["noop"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), data["head_sha"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-1")[1]["ok"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_rebase_lockfile_regenerated(self):
        # Review Focus 3: a conflict only in a lockfile is regenerated, not merged as text.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        cmd = sys.executable + " -c \"open('go.sum','w').write('regen')\""
        _, data = self.gate("rebase", "--branch", "task/OMI-1", env={"OMI_LOCKFILE_CMD_go.sum": cmd})
        self.assertTrue(data["ok"], data)
        self.assertEqual(git(self.hub, "show", "task/OMI-1:go.sum"), "regen")

    def test_lockfile_command_fails_aborts_cleanly(self):
        # Catches: a failing regeneration leaving the gate clone stuck mid-rebase for the next task.
        self.task_commit("OMI-1", {"go.sum": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"go.sum": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        code, data = self.gate("rebase", "--branch", "task/OMI-1",
                               env={"OMI_LOCKFILE_CMD_go.sum": f"{sys.executable} -c \"raise SystemExit(4)\""})
        self.assertEqual(code, 1)
        self.assertIn("failed", data["error"])
        self.assertFalse((self.tmp / "gate" / ".git" / "rebase-merge").exists())
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)

    def test_rebase_real_conflict_aborts(self):
        # Review Focus 3: any other conflict aborts and leaves the branch exactly as it was.
        self.task_commit("OMI-1", {"a.txt": "task\n"})
        before = git(self.hub, "rev-parse", "task/OMI-1")
        self.task_commit("OMI-2", {"a.txt": "develop\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        _, data = self.gate("rebase", "--branch", "task/OMI-1")
        self.assertFalse(data["ok"])
        self.assertEqual(data["conflicts"], ["a.txt"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), before)
        self.assertEqual(git(self.tmp / "gate", "status", "--porcelain"), "")

    def test_ff_only_moves_forward(self):
        # Review Focus 2: develop on the hub only ever moves by fast-forward.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        code, first = self.gate("ff", "--branch", "task/OMI-1")
        self.assertEqual(code, 0)
        self.assertTrue(first["ok"])
        self.assertEqual(git(self.hub, "rev-parse", "develop"), first["develop_sha"])
        self.assertNotIn("task/OMI-1", git(self.hub, "branch"))
        _, second = self.gate("ff", "--branch", "task/OMI-2")
        self.assertEqual(second, {"ok": False, "error": "develop moved"})
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        log = git(self.hub, "log", "--format=%s", "develop").splitlines()
        self.assertEqual(log[:2], ["feat: OMI-2", "feat: OMI-1"])
        self.assertEqual(git(self.hub, "log", "--merges", "--oneline", "develop"), "")

    def test_verify_logs(self):
        log = self.tmp / "logs" / "gate.log"
        code, data = job("gate_job", "verify", "--cwd", self.tmp, "--log", log, "--",
                         f"{sys.executable} -c \"import sys; print('x'); sys.exit(3)\"")
        self.assertEqual(code, 0)
        self.assertFalse(data["ok"])
        self.assertEqual(data["exit"], 3)
        self.assertIn("x", data["tail"])
        self.assertIn("x", log.read_text(encoding="utf-8"))

    def test_bad_branch_is_error_json(self):
        code, data = self.gate("rebase", "--branch", "task/missing")
        self.assertEqual(code, 1)
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()
