"""gate_job.py on real git repos: the same script runs inside the containers."""
import sys
import unittest

from helpers import JOBS, JobRepos, git, job

if str(JOBS) not in sys.path:
    sys.path.insert(0, str(JOBS))
import gate_job  # noqa: E402


class GateJob(JobRepos):
    def test_scope_outside(self):
        # Review Focus 4: a file outside Files fails the gate, whatever the tests say.
        self.task_commit("OMI-1", {"a.txt": "1\n", "b.txt": "2\n"})
        code, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual(code, 0)
        self.assertEqual((data["ok"], data["outside"]), (False, ["b.txt"]))
        _, ok = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt", "b.txt")
        self.assertTrue(ok["ok"])

    def test_scope_patch_id_survives_rebase(self):
        # Catches: patch_id missing from scope, or changing when develop moves with unrelated commits.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, before = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertTrue(before.get("patch_id"))
        self.task_commit("OMI-2", {"b.txt": "2\n"})
        self.assertTrue(self.gate("ff", "--branch", "task/OMI-2")[1]["ok"])
        self.assertTrue(self.gate("rebase", "--branch", "task/OMI-1")[1]["ok"])
        _, after = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual(after.get("patch_id"), before["patch_id"])
        _, empty = self.gate("scope", "--branch", "develop", "--files", "a.txt")
        self.assertIsNone(empty.get("patch_id"))

    def test_scope_branch_equal_to_base_is_empty(self):
        # Catches: a branch with nothing committed passing the gate, then wasting a review and a merge.
        self.task_commit("OMI-1", {"a.txt": "1\n"})
        _, data = self.gate("scope", "--branch", "develop", "--files", "a.txt")
        self.assertEqual((data["ok"], data["outside"], data["empty"]), (False, [], True))
        _, changed = self.gate("scope", "--branch", "task/OMI-1", "--files", "a.txt")
        self.assertEqual((changed["ok"], changed["empty"]), (True, False))

    def test_scope_folder_entry(self):
        self.task_commit("OMI-1", {"a/fixtures/x.jsonl": "1\n", "a/other.py": "2\n"})
        _, data = self.gate("scope", "--branch", "task/OMI-1", "--files", "a/fixtures/")
        self.assertEqual((data["ok"], data["outside"]), (False, ["a/other.py"]))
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
