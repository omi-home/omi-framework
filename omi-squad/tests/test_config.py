"""Squad config: board settings and profiles, leftover squad section, workspace label, repo of an app, locating sibling plugins."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_repo, make_root
from omi_squad import cli, config
from omi_squad.board import Board
from omi_squad.config import ConfigError, SquadError, covers, verify_entries

BASE = {"version": 1, "skills": {"apps": []}}


class VerifyEntries(unittest.TestCase):
    def test_verify_entries(self):
        app = {"path": "fw", "verify": ["a", {"run": "b", "paths": ["./omi-squad/", "x.py"]}, {"run": "c"}]}
        self.assertEqual(verify_entries(app), [("a", []), ("b", ["omi-squad", "x.py"]), ("c", [])])

    def test_verify_entries_rejects_bad_entry(self):
        # Catches: a KeyError/AttributeError crash on a malformed verify entry instead of a config message.
        for bad in ({"paths": ["a"]}, 42, {"run": ""}):
            with self.assertRaisesRegex(ConfigError, "'verify' entry 2 needs a non-empty 'run'"):
                verify_entries({"path": "fw", "verify": ["ok", bad]})

    def test_covers(self):
        self.assertTrue(covers("fw", "fw", ["omi-squad"], ["omi-squad/tests/t.py"]))
        self.assertFalse(covers("fw", "fw", ["omi-squad"], ["omi-squad-old/t.py", "omi-board/x.js"]))
        self.assertTrue(covers("fw", "fw", ["x.py"], ["x.py"]))
        self.assertTrue(covers("fw", "fw", [], ["anything"]))
        # Catches: a folder entry ("omi-board/") not matching a verify target inside it.
        self.assertTrue(covers("omi-framework", "omi-framework", ["omi-board/tests/web"], ["omi-board/"]))
        self.assertFalse(covers("omi-framework", "omi-framework", ["omi-board/tests/web"], ["omi-squad/"]))
        self.assertTrue(covers("ws/repo/api", "ws/repo", ["orders"], ["api/orders/h.go"]))
        self.assertFalse(covers("ws/repo/api", "ws/repo", ["orders"], ["web/orders/h.ts"]))


class Config(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults_from_board(self):
        # Catches: a fresh board not giving the squad its default settings and profiles.
        sq = config.load(make_root(self.tmp, BASE))
        self.assertEqual(sq.max_parallel, 2)
        self.assertEqual(sq.max_attempts, 2)
        self.assertEqual(sq.gate_slots, 2)
        self.assertEqual(sq.base_branch, "develop")
        self.assertEqual(sq.profiles["engineer-deep"], {"harness": "claudecode", "role": "engineer", "model": "opus",
                                                        "effort": "high", "account": None})
        self.assertEqual(sq.profiles["reviewer"]["role"], "reviewer")
        self.assertEqual(len(sq.label), 10)

    def test_settings_and_profiles_from_board_show(self):
        # Catches: squad still reading its settings from omi-setting.json instead of `squad-config show`.
        payload = {"settings": {"runner": "docker", "base_branch": "main", "max_parallel": 3, "max_attempts": 4,
                                "quota_threshold": 90},
                   "accounts": [], "history": [],
                   "profiles": [{"name": "deep", "role": "engineer", "harness": "claudecode", "model": "opus",
                                 "effort": "max", "account": "team"}]}
        root = make_root(self.tmp, {**BASE, "skills": {"apps": [{"path": "sandbox/api"}]}})
        with mock.patch("omi_squad.board.Board.call", return_value=payload) as call:
            sq = config.load(root)
        call.assert_called_once_with("squad-config", "show")
        self.assertEqual((sq.base_branch, sq.max_parallel, sq.max_attempts), ("main", 3, 4))
        self.assertEqual(sq.gate_slots, 2)   # the board has no such key: default
        payload["settings"]["gate_slots"] = 4
        with mock.patch("omi_squad.board.Board.call", return_value=payload):
            self.assertEqual(config.load(root).gate_slots, 4)
        self.assertEqual(sq.profiles, {"deep": {"harness": "claudecode", "role": "engineer", "model": "opus",
                                                "effort": "max", "account": "team"}})
        self.assertEqual(sq.apps, [{"path": "sandbox/api"}])

    def test_board_edits_reach_the_squad(self):
        # Catches: a value set with omi_board.py squad-config not reaching config.load (real board CLI).
        root = make_root(self.tmp, BASE)
        board = Board(root)
        board.call("squad-config", "set", "max_parallel", "3")
        board.call("squad-config", "profile", "add", "quick", "--role", "engineer", "--model", "haiku",
                   "--effort", "low")
        sq = config.load(root)
        self.assertEqual(sq.max_parallel, 3)
        self.assertEqual(sq.profiles["quick"]["model"], "haiku")
        self.assertIn("engineer", sq.profiles)

    def test_leftover_squad_section_refused_before_board(self):
        # Catches: a workspace not yet migrated silently running on board defaults instead of its own settings.
        root = make_root(self.tmp, {**BASE, "squad": {"maxParallel": 3}})
        with mock.patch("omi_squad.board.Board.call") as call, self.assertRaises(ConfigError) as ctx:
            config.load(root)
        call.assert_not_called()
        self.assertEqual(str(ctx.exception), ".omi/omi-setting.json still has a squad section: "
                                             "run omi_board.py squad-config import-setting")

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

    def test_bad_values_refused_by_board_one_line(self):
        # Catches: a bad setting reaching the squad, or a refusal that is a traceback or does not name the key.
        root = make_root(self.tmp, BASE)
        for args in (("set", "max_parallel", "0"), ("set", "runner", "host"),
                     ("profile", "add", "x", "--role", "tester", "--model", "m", "--effort", "low"),
                     ("profile", "add", "x", "--role", "engineer", "--model", "sonnet", "--effort", "ultra")):
            with self.subTest(args=args), self.assertRaises(SquadError) as ctx:
                Board(root).call("squad-config", *args)
            self.assertNotIn("\n", str(ctx.exception))
        self.assertEqual(config.load(root).max_parallel, 2)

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
        # Catches: a checkout's squad using an installed plugin instead of the checkout's sibling
        # (mixed versions crash on a newer board.db), picking another project's install, or ignoring the override.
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
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}), \
                mock.patch.object(config, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-squad"):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), mine)   # installed, no sibling
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": str(override)}), \
                mock.patch.object(config, "PLUGIN_DIR", self.tmp / "checkout" / "omi-squad"):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), override)
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", self.tmp / "nohome"),
                             PLUGIN.parent / "omi-board")
        # sibling present + installed here: sibling wins; without sibling: installed wins
        sibling = self.tmp / "checkout" / "omi-board"
        sibling.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}), \
                mock.patch.object(config, "PLUGIN_DIR", self.tmp / "checkout" / "omi-squad"):
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), sibling)
            sibling.rmdir()
            self.assertEqual(config.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), mine)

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
