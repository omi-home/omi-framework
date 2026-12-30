"""git_change: the branch's own changes against the merge base of origin/<base> and HEAD."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_lint.change.adapters.git_change import GitChange
from omi_lint.shared.domain.config import ConfigError


def git(repo, *args, check=True):
    result = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(repo), *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result


def write(repo, rel, text):
    p = Path(repo) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


class Repo(unittest.TestCase):
    """A bare origin with `develop`, a clone `work` on it, and the `task/a` branch."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.origin = self.dir / "origin.git"
        git(self.dir, "init", "--bare", "-b", "develop", str(self.origin))
        self.work = self.dir / "work"
        git(self.dir, "clone", "-q", str(self.origin), str(self.work))
        git(self.work, "config", "user.email", "t@t")
        git(self.work, "config", "user.name", "t")
        write(self.work, "a.py", "x = 1\n")
        write(self.work, "tests/test_a.py", "def test_one():\n    assert True\n")
        commit(self.work, "base")
        git(self.work, "push", "-q", "origin", "develop")
        self.clone = self.dir / "clone"
        git(self.dir, "clone", "-q", str(self.origin), str(self.clone))
        git(self.clone, "config", "user.email", "t@t")
        git(self.clone, "config", "user.name", "t")
        git(self.clone, "checkout", "-q", "-B", "task/a", "origin/develop")

    def change(self):
        return GitChange(self.work, "develop")


class Changed(Repo):
    def test_only_the_branch_changes_after_develop_moved(self):
        # Catches: files develop gained after the fork being judged against the task.
        write(self.work, "w.py", "x = 2\n")
        commit(self.work, "work change")
        git(self.work, "push", "-q", "origin", "HEAD:task/a")
        # develop moves on a separate clone.
        other = self.dir / "other"
        git(self.dir, "clone", "-q", str(self.origin), str(other))
        git(other, "config", "user.email", "t@t")
        git(other, "config", "user.name", "t")
        write(other, "d.py", "x = 3\n")
        commit(other, "develop change")
        git(other, "push", "-q", "origin", "develop")
        git(self.work, "fetch", "-q", "--prune", "origin")
        self.assertEqual(self.change().changed(), ["w.py"])

    def test_non_ascii_path_is_not_quoted(self):
        # Catches: a path with é compared quoted ("tests/test_\303\251.py") and so judged outside Files.
        write(self.work, "tests/test_é.py", "def test_e():\n    pass\n")
        commit(self.work, "add é test")
        self.assertIn("tests/test_é.py", self.change().changed())
        self.assertEqual(self.change().head_text("tests/test_é.py"), "def test_e():\n    pass\n")
        self.assertEqual(self.change().base_text("tests/test_é.py"), "")

    def test_renamed_test_file_is_added(self):
        # Catches: a rename target never being judged for collection.
        write(self.work, "tests/test_renamed.py", "def test_one():\n    assert True\n")
        git(self.work, "rm", "-q", "tests/test_a.py")
        commit(self.work, "rename")
        self.assertEqual(self.change().added(), ["tests/test_renamed.py"])
        self.assertIn("tests/test_a.py", self.change().changed())

    def test_uncommitted_files_are_counted_not_judged(self):
        # Catches: an uncommitted edit vanishing, or being judged as if committed.
        write(self.work, "w.py", "x = 2\n")
        commit(self.work, "work change")
        write(self.work, "w.py", "x = 3\n")          # modified, not committed
        write(self.work, "u.py", "x = 4\n")          # untracked
        self.assertEqual(self.change().changed(), ["w.py"])
        self.assertEqual(self.change().uncommitted(), 2)

    def test_diff_and_texts(self):
        # Catches: diff lines counted at the wrong paths, or a base text read at HEAD.
        write(self.work, "a.py", "x = 2\n# note\n")
        commit(self.work, "edit")
        change = self.change()
        self.assertEqual(change.changed(), ["a.py"])
        self.assertEqual(change.added(), [])
        self.assertIn("+# note", change.diff())
        self.assertEqual(change.base_text("a.py"), "x = 1\n")
        self.assertEqual(change.head_text("a.py"), "x = 2\n# note\n")
        self.assertEqual(change.base_text("missing.py"), "")

    def test_path_outside_repo_raises_in_ls_tree(self):
        # Catches: a path outside the repo being treated as "not there" instead of failing.
        with self.assertRaises(ConfigError):
            self.change().head_text("../outside.py")

    def test_gitlink_head_text_is_not_a_file(self):
        # Catches: a gitlink, which `git show HEAD:sub` cannot print, failing the check instead of reading as
        # "not a file".
        git(self.work, "update-index", "--add", "--cacheinfo",
            "160000,1111111111111111111111111111111111111111,sub")
        git(self.work, "commit", "-q", "-m", "gitlink")
        self.assertEqual(self.change().head_text("sub"), "")

    def test_folder_head_text_is_not_a_file(self):
        # Catches: `git show HEAD:<folder>` printing the folder's listing, so a folder passes as a file.
        write(self.work, "pkg/b.py", "x = 1\n")
        commit(self.work, "pkg")
        change = self.change()
        for path in ("pkg", "pkg/"):
            with self.subTest(path=path):
                self.assertEqual(change.head_text(path), "")
        self.assertEqual(change.head_text("pkg/b.py"), "x = 1\n")

    def test_folder(self):
        # Catches: subfolder files named as direct files, non-ASCII names quoted, or a missing
        # folder failing instead of reading as empty.
        write(self.work, "pkg/b.py", "x = 1\n")
        write(self.work, "pkg/sub/c.py", "x = 2\n")
        write(self.work, "pkg/tệp_test.go", "package pkg\n")
        commit(self.work, "pkg")
        change = self.change()
        self.assertEqual(change.folder(""), ["a.py"])
        self.assertEqual(change.folder("pkg"), ["pkg/b.py", "pkg/tệp_test.go"])
        self.assertEqual(change.folder("pkg/sub"), ["pkg/sub/c.py"])
        self.assertEqual(change.folder("tests"), ["tests/test_a.py"])
        self.assertEqual(change.folder("nope"), [])

    def test_has_test(self):
        # Catches: a proof naming a test that exists passing as missing, or naming only a
        # comment/prefix passing as existing.
        seed = ("class Rules:\n"
                "    def test_quota(self):\n"
                "        pass\n"
                "    async def test_async(self):\n"
                "        pass\n")
        write(self.work, "tests/test_a.py", seed)
        write(self.work, "svc/repo_test.go",
              "package svc\n\nfunc TestScan(t *testing.T) {}\n\n"
              "func (s *Suite) TestSuiteOnly(t *testing.T) {}\n\n"
              "# test_commented only in a comment\n"
              "// test_commented\n")
        write(self.work, "cs/TestGroups.cs",
              "public class G {\n void TestVoidOnly() {}\n Task TestTaskOnly() { return null; }\n}\n")
        write(self.work, "tests/test_b.py", "class TestQuota(unittest.TestCase):\n    pass\n")
        commit(self.work, "tests")
        change = self.change()
        self.assertTrue(change.has_test("TestQuota"))       # Python test class
        self.assertTrue(change.has_test("test_quota"))      # Python method
        self.assertTrue(change.has_test("test_async"))      # async def
        self.assertTrue(change.has_test("TestScan"))        # Go function
        self.assertTrue(change.has_test("TestSuiteOnly"))   # Go suite method only
        self.assertTrue(change.has_test("TestVoidOnly"))    # C# void only
        self.assertTrue(change.has_test("TestTaskOnly"))    # C# Task only
        self.assertFalse(change.has_test("test_quo"))       # only a prefix of test_quota
        self.assertFalse(change.has_test("test_quota_extra"))  # test name is a prefix of this
        self.assertFalse(change.has_test("test_commented"))    # only a comment holds it
        self.assertFalse(change.has_test("TestScanExtra"))

    def test_has_test_without_a_head_commit_is_a_config_error(self):
        # Catches: git grep failing for a reason other than "no match" (exit 128 in a repo
        # with no HEAD commit) being read as "the test does not exist".
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        empty = Path(tmp.name) / "empty"
        git(Path(tmp.name), "init", "-q", str(empty))
        with self.assertRaises(ConfigError) as caught:
            GitChange(empty, "develop").has_test("test_quota")
        self.assertIn("git grep", str(caught.exception))

    def test_unknown_base_is_a_config_error(self):
        # Catches: a typo'd base branch silently judging nothing.
        with self.assertRaises(ConfigError) as caught:
            GitChange(self.work, "no-such-branch").changed()
        self.assertIn("git merge-base", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
