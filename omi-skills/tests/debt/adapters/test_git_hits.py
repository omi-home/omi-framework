"""git_hits: marker lines and blame from git."""
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.debt.adapters.git_hits import GitBlame, GitHits  # noqa: E402


class GitHitsTest(unittest.TestCase):
    def test_none_when_git_is_not_usable(self):
        # Catches: missing git reported as "no markers" instead of falling back to the walk.
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("subprocess.run", side_effect=OSError):
                self.assertIsNone(GitHits().hits(Path(tmp), "", "shortcut"))

    def test_blame_outside_a_git_repo_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text("# shortcut: x, y\n", encoding="utf-8")
            self.assertEqual(GitBlame().blame(Path(tmp), "a.py", 1), "")


if __name__ == "__main__":
    unittest.main()
