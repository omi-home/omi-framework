"""Squad config: defaults, one-line errors, workspace label, repo of an app, locating sibling plugins."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_repo, make_root
from omi_squad import cli, config
from omi_squad.config import ConfigError, SquadError

BASE = {"version": 1, "skills": {"apps": []}}
PROFILE = {"harness": "claudecode", "role": "engineer", "model": "m", "effort": "low"}


class Config(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults_when_section_missing(self):
        # Catches: a workspace without a squad section failing, or defaults drifting from spec 6.2.
        sq = config.load(make_root(self.tmp, BASE))
        self.assertEqual(sq.max_parallel, 2)
        self.assertEqual(sq.max_attempts, 2)
        self.assertEqual(sq.base_branch, "develop")
        self.assertEqual(sq.profiles["engineer-deep"],
                         {"harness": "claudecode", "role": "engineer", "model": "opus", "effort": "high"})
        self.assertEqual(sq.profiles["reviewer"]["role"], "reviewer")
        self.assertEqual(len(sq.label), 10)

    def test_root_is_absolute(self):
        # Catches: `--root .` leaving a relative hub path that `git -C <repo>` reads against the repo (first real run).
        root = make_root(self.tmp, BASE)
        old = os.getcwd()
        os.chdir(root)
        try:
            sq = config.load(Path("."))
        finally:
            os.chdir(old)
        self.assertTrue(sq.root.is_absolute())
        self.assertEqual(sq.root, root.resolve())

    def test_bad_values_one_line(self):
        # Catches: a bad config crashing with a traceback or a multi-line message that does not name the key.
        cases = {
            "runner": {"runner": "host"},
            "maxParallel": {"maxParallel": 0},
            "maxAttempts": {"maxAttempts": "2"},
            "harness": {"profiles": {"x": {**PROFILE, "harness": "codex"}}},
            "role": {"profiles": {"x": {**PROFILE, "role": "tester"}}},
            "effort": {"profiles": {"x": {**PROFILE, "effort": "ultra"}}},
            "maxParalel": {"maxParalel": 2},
        }
        for key, squad in cases.items():
            with self.subTest(key=key):
                root = make_root(self.tmp / key, {**BASE, "squad": squad})
                with self.assertRaises(ConfigError) as ctx:
                    config.load(root)
                self.assertNotIn("\n", str(ctx.exception))
                self.assertIn(key, str(ctx.exception))

    def test_unreadable_setting(self):
        root = make_root(self.tmp, "{not json")
        with self.assertRaises(ConfigError) as ctx:
            config.load(root)
        self.assertIn("omi-setting.json", str(ctx.exception))

    def test_label_stable_and_case_blind(self):
        # Catches: the same workspace getting two labels (and so two sets of containers) on a case-blind disk.
        self.assertEqual(config.label_of("E:/Orgs/X"), config.label_of("e:/orgs/x"))
        self.assertNotEqual(config.label_of("E:/Orgs/X"), config.label_of("E:/Orgs/Y"))
        self.assertRegex(config.label_of("E:/Orgs/X"), r"^[0-9a-f]{10}$")

    def test_repo_of(self):
        root = make_root(self.tmp, BASE)
        make_repo(root / "sandbox" / "api")
        (root / "sandbox" / "api" / "cmd").mkdir()
        self.assertEqual(config.repo_of(root, "sandbox/api"), "sandbox/api")
        self.assertEqual(config.repo_of(root, "sandbox/api/cmd"), "sandbox/api")
        (root / "plain").mkdir()
        with self.assertRaises(SquadError) as ctx:
            config.repo_of(root, "plain")
        self.assertIn("plain: not inside a git repository", str(ctx.exception))

    def test_locate_plugin_order(self):
        # Catches: picking another project's install of the plugin, or ignoring the override.
        root = make_root(self.tmp / "ws", BASE)
        home = self.tmp / "home"
        mine, other = self.tmp / "mine", self.tmp / "other"
        mine.mkdir(); other.mkdir()
        installed = home / ".claude" / "plugins" / "installed_plugins.json"
        installed.parent.mkdir(parents=True)
        installed.write_text(json.dumps({"version": 2, "plugins": {"omi-board@omi-framework": [
            {"scope": "project", "projectPath": "C:\\elsewhere", "installPath": str(other)},
            {"scope": "project", "projectPath": str(root).upper(), "installPath": str(mine)},
        ]}}), encoding="utf-8")
        override = self.tmp / "override"
        override.mkdir()
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": str(override)}):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), override)
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), mine)
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", self.tmp / "nohome"),
                             PLUGIN.parent / "omi-board")

    def test_locate_plugin_missing(self):
        with mock.patch.object(config, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-squad"), \
                mock.patch.dict(os.environ, {"X_DIR": ""}):
            with self.assertRaises(ConfigError) as ctx:
                config.locate_plugin("omi-board", self.tmp, "X_DIR", self.tmp)
        self.assertIn("omi-board", str(ctx.exception))

    def test_git_root_refused(self):
        repo = make_repo(self.tmp / "repo")
        with self.assertRaises(ConfigError) as ctx:
            cli.check_root(repo)
        self.assertIn("is a git repository root", str(ctx.exception))

    def test_cli_exit_code_for_git_root(self):
        repo = make_repo(self.tmp / "repo")
        with mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["--root", str(repo)]), 2)


if __name__ == "__main__":
    unittest.main()
