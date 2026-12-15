"""slot_job.py on real git repos: the same script runs inside the containers."""
import unittest

from helpers import JobRepos, commit, git, job


class SlotJob(JobRepos):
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


if __name__ == "__main__":
    unittest.main()
