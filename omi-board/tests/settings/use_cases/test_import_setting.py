"""omi_board.settings.use_cases.import_setting and adapters.setting_file: omi-setting.json onto an empty board."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_root, run_cli, run_cli_json

from omi_board.entry.wiring import settings_ports
from omi_board.profiles.domain.defaults import DEFAULT_PROFILES
from omi_board.settings.adapters.setting_file import SettingFile
from omi_board.settings.use_cases.import_setting import import_setting
from omi_board.shared.adapters.sqlite.connection import open_board, transaction

TOKEN = "oauth-tok-98765"

# A copy of the workspace's .omi/omi-setting.json as of 2026-12-07 (squad section still in the file).
WORKSPACE_SETTING = """{
  "version": 1,
  "skills": {
    "apps": [
      {
        "path": "omi-framework",
        "stack": "plugin",
        "verify": [
          "python3 -m unittest discover -s omi-board/tests",
          "python3 -m unittest discover -s omi-squad/tests",
          "python3 -m unittest discover -s omi-skills/tests",
          "[ ! -d omi-board/tests/web ] || node --test omi-board/tests/web/*.test.mjs"
        ]
      }
    ],
    "verify": [],
    "mode": "block"
  },
  "squad": {
    "runner": "docker",
    "baseBranch": "develop",
    "maxParallel": 2,
    "maxAttempts": 2,
    "harnesses": {
      "claudecode": {
        "auth": "subscription"
      }
    },
    "profiles": {
      "engineer": {
        "harness": "claudecode",
        "role": "engineer",
        "model": "sonnet",
        "effort": "medium"
      },
      "engineer-deep": {
        "harness": "claudecode",
        "role": "engineer",
        "model": "opus",
        "effort": "medium"
      },
      "reviewer": {
        "harness": "claudecode",
        "role": "reviewer",
        "model": "opus",
        "effort": "medium"
      }
    }
  }
}
"""


class ImportSetting(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name, WORKSPACE_SETTING)
        self.file = self.root / ".omi/omi-setting.json"
        self.conn = open_board(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def import_(self, *args):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}):
            return run_cli(self.root, "squad-config", "import-setting", *args)

    def test_import_without_profiles_says_the_account_is_off(self):
        # Catches: import-setting creating a model-less `default` subscription without saying it is off.
        self.file.write_text('{"version": 1, "squad": {"baseBranch": "develop"}}')
        code, out, err = self.import_()
        self.assertEqual(code, 0, err)
        self.assertIn("default is off until it has models and is enabled", out)

    def test_import_workspace_setting(self):
        # Catches: profiles not copied (defaults kept), no default account, squad left in the file, a lossy .bak.
        code, out, err = self.import_("--json")
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["imported"])
        self.assertNotIn(TOKEN, out)
        shown = run_cli_json(self.root, "squad-config", "show")
        self.assertEqual([(p["name"], p["role"], p["model"], p["effort"]) for p in shown["profiles"]
                          if p["role"] != "quality-control-engineer"],
                         [("engineer-deep", "engineer", "opus", "medium"), ("reviewer", "reviewer", "opus", "medium"),
                          ("engineer", "engineer", "sonnet", "medium"),
                          ("reviewer-medium", "reviewer", "sonnet", "medium"),
                          ("engineer-low", "engineer", "sonnet", "low")])
        self.assertEqual(shown["settings"]["base_branch"], "develop")
        imported = {"engineer", "engineer-deep", "reviewer"}
        self.assertTrue(all(p["enabled"] for p in shown["profiles"] if p["name"] in imported))
        [account] = shown["accounts"]
        self.assertEqual((account["name"], account["kind"], account["priority"], account["models"]),
                         ("default", "subscription", 1, ["sonnet", "opus"]))
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "default")[1], TOKEN + "\n")
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn("squad", json.loads(text))
        self.assertEqual(json.loads(text)["skills"], json.loads(WORKSPACE_SETTING)["skills"])
        self.assertTrue(text.startswith('{\n  "version": 1,') and text.endswith("}\n") and "\r" not in text)
        self.assertEqual((self.root / ".omi/omi-setting.json.bak").read_bytes(), WORKSPACE_SETTING.encode())
        self.assertEqual(json.loads(self.import_("--json")[1]), {"imported": False})

    def test_import_keeps_required_profile_left_out(self):
        # Catches: an import whose file omits a profile omi-squad needs, refused, or that profile removed.
        setting = json.loads(WORKSPACE_SETTING)
        del setting["squad"]["profiles"]["engineer-deep"]
        self.file.write_text(json.dumps(setting), encoding="utf-8")
        code, _, err = self.import_()
        self.assertEqual(code, 0, err)
        profiles = run_cli_json(self.root, "squad-config", "show")["profiles"]
        default = next(p for p in DEFAULT_PROFILES if p["name"] == "engineer-deep")
        self.assertIn(default, profiles)

    def test_import_setting_levels(self):
        # Catches: imported profiles without the level omi-squad picks them by, or no medium reviewer.
        setting = json.loads(WORKSPACE_SETTING)
        setting["squad"]["profiles"]["mine"] = {"role": "engineer", "model": "haiku", "effort": "low"}
        del setting["squad"]["profiles"]["reviewer"]
        self.file.write_text(json.dumps(setting), encoding="utf-8")
        code, _, err = self.import_()
        self.assertEqual(code, 0, err)
        shown = run_cli_json(self.root, "squad-config", "show")["profiles"]
        self.assertEqual(sorted((p["name"], p["level"]) for p in shown if p["role"] != "quality-control-engineer"),
                         [("engineer", "medium"), ("engineer-deep", "high"), ("engineer-low", "low"), ("mine", "medium"),
                          ("reviewer", "high"), ("reviewer-medium", "medium")])

    def test_import_without_token_leaves_account_without_secret(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(run_cli(self.root, "squad-config", "import-setting")[0], 0)
        self.assertFalse(run_cli_json(self.root, "squad-config", "show")["accounts"][0]["has_secret"])

    def test_import_refused_when_board_holds_config(self):
        # Catches: an import that overwrites settings the user already made on the board.
        run_cli_json(self.root, "squad-config", "set", "max_parallel", "4")
        code, _, err = self.import_()
        self.assertEqual(code, 1)
        self.assertIn("already", err)
        self.assertEqual(self.file.read_text(encoding="utf-8"), WORKSPACE_SETTING)
        self.assertFalse((self.root / ".omi/omi-setting.json.bak").exists())
        self.assertEqual(run_cli_json(self.root, "squad-config", "show")["accounts"], [])

    def test_import_setting_use_case_directly(self):
        # Catches: the import use case's refuses/no-file answers (the CLI tests above drive it through cli).
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            self.assertEqual(SettingFile(root).read(), (None, None))
            conn = open_board(root)
            with transaction(conn), mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}):
                result = import_setting(settings_ports(conn), "main")
            self.assertEqual(result["data"], {"imported": False})
            self.assertEqual(result["text"], "no .omi/omi-setting.json: nothing to import")
            conn.close()


if __name__ == "__main__":
    unittest.main()
