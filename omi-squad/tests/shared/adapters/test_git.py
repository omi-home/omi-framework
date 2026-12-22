"""Git adapter: stdout of a repo command, and a failure raised as one readable line."""
import tempfile
import unittest
from pathlib import Path

from helpers import git, make_repo
from omi_squad.shared.adapters.git import Git
from omi_squad.shared.domain.errors import SquadError


class GitRun(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = make_repo(Path(self._tmp.name) / "repo")

    def tearDown(self):
        self._tmp.cleanup()

    def test_run_returns_stdout_and_raises_on_failure(self):
        # Catches: git output kept unstripped, or a failed command swallowed instead of one SquadError line.
        self.assertEqual(Git().run(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "develop")
        with self.assertRaises(SquadError) as ctx:
            Git().run(self.repo, "rev-parse", "--verify", "refs/heads/nope")
        self.assertTrue(str(ctx.exception).startswith("git rev-parse: "), str(ctx.exception))

    def test_run_without_check_returns_stdout_or_empty(self):
        # Catches: a probe (branch exists?) raising instead of letting the caller decide.
        self.assertEqual(Git().run(self.repo, "branch", "--show-current", check=False), "develop")
        self.assertEqual(Git().run(self.repo, "rev-parse", "--verify", "-q", "refs/heads/nope", check=False), "")

    def test_fast_forward_true_when_ref_is_ahead_false_when_diverged(self):
        # Catches: a fast-forward that reports success for a diverged ref, or fails for an ahead one.
        git(self.repo, "checkout", "-q", "-b", "ahead")
        (self.repo / "a.txt").write_text("a", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "ahead")
        git(self.repo, "checkout", "-q", "develop")
        self.assertTrue(Git().fast_forward(self.repo, "ahead"))
        self.assertTrue((self.repo / "a.txt").exists())
        git(self.repo, "checkout", "-q", "-b", "other", "HEAD~1")
        (self.repo / "b.txt").write_text("b", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "other")
        self.assertFalse(Git().fast_forward(self.repo, "develop"))


if __name__ == "__main__":
    unittest.main()
