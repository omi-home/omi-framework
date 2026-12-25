"""Settings file adapter: board settings and profiles, the leftover squad section, locating sibling plugins."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PLUGIN, make_repo, make_root
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain.errors import ConfigError, SquadError

BASE = {"version": 1, "skills": {"apps": []}}


class SettingsFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_defaults_from_board(self):
        # Catches: a fresh board not giving the squad its default settings and profiles.
        sq = settings_file.load(make_root(self.tmp, BASE))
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
        with mock.patch("omi_squad.shared.adapters.board_client.BoardClient.call", return_value=payload) as call:
            sq = settings_file.load(root)
        call.assert_called_once_with("squad-config", "show")
        self.assertEqual((sq.base_branch, sq.max_parallel, sq.max_attempts), ("main", 3, 4))
        self.assertEqual(sq.gate_slots, 2)   # the board has no such key: default
        payload["settings"]["gate_slots"] = 4
        with mock.patch("omi_squad.shared.adapters.board_client.BoardClient.call", return_value=payload):
            self.assertEqual(settings_file.load(root).gate_slots, 4)
        self.assertEqual(sq.profiles, {"deep": {"harness": "claudecode", "role": "engineer", "model": "opus",
                                                "effort": "max", "account": "team"}})
        self.assertEqual(sq.apps, [{"path": "sandbox/api"}])

    def test_board_edits_reach_the_squad(self):
        # Catches: a value set with omi_board.py squad-config not reaching settings_file.load (real board CLI).
        root = make_root(self.tmp, BASE)
        board = BoardClient(root)
        board.call("squad-config", "set", "max_parallel", "3")
        board.call("squad-config", "profile", "add", "quick", "--role", "engineer", "--model", "haiku",
                   "--effort", "low")
        sq = settings_file.load(root)
        self.assertEqual(sq.max_parallel, 3)
        self.assertEqual(sq.profiles["quick"]["model"], "haiku")
        self.assertIn("engineer", sq.profiles)

    def test_quality_control_docker(self):
        # Catches: the host's Docker given without being asked for (a non-empty "off" read as true, an older board
        # without the key), or the setting not reaching the squad.
        root = make_root(self.tmp, BASE)
        board = BoardClient(root)
        self.assertIs(settings_file.load(root).quality_control_docker, False)
        for value, want in (("on", True), ("off", False)):
            with self.subTest(value):
                board.call("squad-config", "set", "quality_control_docker", value)
                self.assertIs(settings_file.load(root).quality_control_docker, want)
        config = board.call("squad-config", "show")
        del config["settings"]["quality_control_docker"]
        with mock.patch("omi_squad.shared.adapters.board_client.BoardClient.call", return_value=config):
            self.assertIs(settings_file.load(root).quality_control_docker, False)

    def test_leftover_squad_section_refused_before_board(self):
        # Catches: a workspace not yet migrated silently running on board defaults instead of its own settings.
        root = make_root(self.tmp, {**BASE, "squad": {"maxParallel": 3}})
        with mock.patch("omi_squad.shared.adapters.board_client.BoardClient.call") as call, self.assertRaises(ConfigError) as ctx:
            settings_file.load(root)
        call.assert_not_called()
        self.assertEqual(str(ctx.exception), ".omi/omi-setting.json still has a squad section: "
                                             "run omi_board.py squad-config import-setting")

    def test_root_is_absolute(self):
        # Catches: `--root .` leaving a relative hub path that `git -C <repo>` reads against the repo (first real run).
        root = make_root(self.tmp, BASE)
        old = os.getcwd()
        os.chdir(root)
        try:
            sq = settings_file.load(Path("."))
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
                BoardClient(root).call("squad-config", *args)
            self.assertNotIn("\n", str(ctx.exception))
        self.assertEqual(settings_file.load(root).max_parallel, 2)

    def test_field_feedback_section(self):
        # Catches: the section not reaching the squad, or a workspace-less one binding a framework board.
        section = {"workspace": "/fw", "project_label": False, "redact": ["minibox"]}
        self.assertEqual(settings_file.load(make_root(self.tmp / "a", {**BASE, "field_feedback": section}))
                         .field_feedback, section)
        self.assertEqual(settings_file.load(make_root(self.tmp / "b", {**BASE, "field_feedback": {"workspace": "/fw"}}))
                         .field_feedback, {"workspace": "/fw", "project_label": True, "redact": []})
        self.assertIsNone(settings_file.load(make_root(self.tmp / "c", {**BASE, "field_feedback": {"redact": []}}))
                          .field_feedback)
        self.assertIsNone(settings_file.load(make_root(self.tmp / "d", BASE)).field_feedback)

    def test_field_feedback_bad_types(self):
        bad = {"not an object": ["x"], "workspace": {"workspace": 1},
               "project_label": {"workspace": "/fw", "project_label": "no"},
               "redact list": {"workspace": "/fw", "redact": "minibox"},
               "redact words": {"workspace": "/fw", "redact": [1]}}
        for name, section in bad.items():
            with self.subTest(name), self.assertRaises(ConfigError) as ctx:
                settings_file.load(make_root(self.tmp / name.replace(" ", "-"), {**BASE, "field_feedback": section}))
            self.assertTrue(str(ctx.exception).startswith(".omi/omi-setting.json: field_feedback"), str(ctx.exception))

    def test_constraints_path_kept(self):
        # Catches: the `constraints` path not reaching the squad, or "null"/absent turning into a path.
        root = make_root(self.tmp, {**BASE, "constraints": "docs/constraints.md"})
        (root / "docs").mkdir()
        (root / "docs" / "constraints.md").write_text("﻿- Rule.\n", encoding="utf-8")
        self.assertEqual(settings_file.load(root).constraints, "docs/constraints.md")
        self.assertIsNone(settings_file.load(make_root(self.tmp / "null", {**BASE, "constraints": None})).constraints)
        self.assertIsNone(settings_file.load(make_root(self.tmp / "none", BASE)).constraints)

    def test_constraints_bad_values_refused(self):
        # Catches: a mistyped or broken `constraints` silently ignored (no rules, no error).
        def root_of(name, value, setup=None):
            root = make_root(self.tmp / name, {**BASE, "constraints": value})
            (root / "docs").mkdir(exist_ok=True)
            if setup:
                setup(root)
            return root

        cases = [
            ("number", 42, None, "42", None),
            ("empty", "", None, "''", "must be a non-empty string"),
            ("absolute", str((self.tmp / "absolute" / "docs" / "constraints.md").resolve()),
             lambda r: (r / "docs" / "constraints.md").write_text("- rule\n", encoding="utf-8"),
             "constraints.md", "relative to the workspace"),
            ("outside", "../x.md", lambda r: (r.parent / "x.md").write_text("- outside\n", encoding="utf-8"),
             "../x.md", "outside the workspace"),
            ("missing", "docs/missing.md", None, "docs/missing.md", "file not found"),
            ("folder", "docs", None, "docs", "file not found"),
            ("blank", "docs/blank.md",
             lambda r: (r / "docs" / "blank.md").write_text("  \n", encoding="utf-8"), "docs/blank.md", None),
            ("bom-only", "docs/bom.md",
             lambda r: (r / "docs" / "bom.md").write_text("﻿\n\n", encoding="utf-8"), "docs/bom.md", None),
            ("not-utf8", "docs/bad.md",
             lambda r: (r / "docs" / "bad.md").write_bytes(b"\xff\xfe not utf-8"), "docs/bad.md", None),
        ]
        for name, value, setup, named, reason in cases:
            with self.subTest(name), self.assertRaises(ConfigError) as ctx:
                settings_file.load(root_of(name, value, setup))
            message = str(ctx.exception)
            self.assertTrue(message.startswith(".omi/omi-setting.json: constraints"), message)
            self.assertIn(named, message)
            if reason:
                self.assertIn(reason, message)

    def test_unreadable_setting(self):
        root = make_root(self.tmp, "{not json")
        with self.assertRaises(ConfigError) as ctx:
            settings_file.load(root)
        self.assertIn("omi-setting.json", str(ctx.exception))

    def test_repo_of(self):
        root = make_root(self.tmp, BASE)
        make_repo(root / "sandbox" / "api")
        (root / "sandbox" / "api" / "cmd").mkdir()
        self.assertEqual(settings_file.repo_of(root, "sandbox/api"), "sandbox/api")
        self.assertEqual(settings_file.repo_of(root, "sandbox/api/cmd"), "sandbox/api")
        (root / "plain").mkdir()
        with self.assertRaises(SquadError) as ctx:
            settings_file.repo_of(root, "plain")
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
                mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-squad"):
            self.assertEqual(settings_file.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), mine)   # installed, no sibling
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": str(override)}), \
                mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "checkout" / "omi-squad"):
            self.assertEqual(settings_file.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), override)
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}):
            self.assertEqual(settings_file.locate_plugin("omi-board", root, "OMI_BOARD_DIR", self.tmp / "nohome"),
                             PLUGIN.parent / "omi-board")
        # sibling present + installed here: sibling wins; without sibling: installed wins
        sibling = self.tmp / "checkout" / "omi-board"
        sibling.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"OMI_BOARD_DIR": ""}), \
                mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "checkout" / "omi-squad"):
            self.assertEqual(settings_file.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), sibling)
            sibling.rmdir()
            self.assertEqual(settings_file.locate_plugin("omi-board", root, "OMI_BOARD_DIR", home), mine)

    def test_locate_plugin_missing(self):
        with mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "nowhere" / "omi-squad"), \
                mock.patch.dict(os.environ, {"X_DIR": ""}):
            with self.assertRaises(ConfigError) as ctx:
                settings_file.locate_plugin("omi-board", self.tmp, "X_DIR", self.tmp)
        self.assertIn("omi-board", str(ctx.exception))

    def test_locate_plugin_override_missing(self):
        # Catches: a plugin folder variable naming a missing folder (or a file) returning that path
        # unchecked, so the failure comes later as a traceback instead of one line naming the variable;
        # also heard a sibling existing: a bad override never falls back to the sibling or install.
        missing = self.tmp / "does-not-exist"
        sibling = self.tmp / "checkout" / "omi-lint"
        sibling.mkdir(parents=True)
        a_file = sibling.parent / "a-file"
        a_file.write_text("not a folder\n", encoding="utf-8")
        root = make_root(self.tmp / "ws", BASE)
        for value in (missing, a_file):
            with self.subTest(value=str(value)):
                with mock.patch.dict(os.environ, {"OMI_LINT_DIR": str(value)}), \
                        mock.patch.object(settings_file, "PLUGIN_DIR", self.tmp / "checkout" / "omi-squad"):
                    with self.assertRaises(ConfigError) as ctx:
                        settings_file.locate_plugin("omi-lint", root, "OMI_LINT_DIR", self.tmp / "home")
                self.assertEqual(str(ctx.exception),
                                 f"OMI_LINT_DIR names a folder that does not exist: {value}")


if __name__ == "__main__":
    unittest.main()
