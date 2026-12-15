"""CLI main: the parser's commands, root checks, and errors mapped to one stderr line and an exit code."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_repo, make_root, run_cli
from omi_squad.entry.cli import main
from omi_squad.shared.domain.errors import ConfigError

COMMANDS = {"setup", "status", "up", "init", "next", "sync", "run", "fix", "review-plan", "quality-control",
            "release", "gate", "merge", "collect", "down", "clean"}


class Main(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_parser_has_every_command(self):
        parser = main.build_parser()
        names = {name for action in parser._subparsers._group_actions for name in action.choices}
        self.assertEqual(names, COMMANDS)

    def test_git_root_refused(self):
        repo = make_repo(self.tmp / "repo")
        with self.assertRaises(ConfigError) as ctx:
            main.check_root(repo)
        self.assertIn("is a git repository root", str(ctx.exception))

    def test_cli_exit_code_for_git_root(self):
        repo = make_repo(self.tmp / "repo")
        with mock.patch("sys.stderr"):
            self.assertEqual(main.main(["--root", str(repo)]), 2)

    def test_usage_errors_exit_1(self):
        root = make_root(self.tmp / "ws")
        self.assertEqual(run_cli(root)[0:3:2], (1, "omi-squad: no command; see --help\n"))
        code, _, err = run_cli(root, "nope")
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("omi-squad: "), err)


if __name__ == "__main__":
    unittest.main()
