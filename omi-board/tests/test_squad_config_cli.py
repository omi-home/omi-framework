"""`squad-config` CLI: secrets by stdin only, account models, pick, import from omi-setting.json, run accounts."""
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board import squad_config as sc

SECRET = "sk-abc12345"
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


def with_stdin(text, fn, *args):
    with mock.patch("sys.stdin", io.StringIO(text)):
        return fn(*args)


class SquadConfigCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def add_x(self, on=True):
        out = with_stdin(SECRET + "\n", run_cli_json, self.root, "squad-config", "account", "add", "x",
                         "--kind", "subscription", "--secret", "-")
        run_cli_json(self.root, "squad-config", "account", "models", "x", "--add", "sonnet", "--add", "opus", "--add", "haiku")
        run_cli_json(self.root, "squad-config", "account", "edit", "x", "--enable")
        for p in (("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low") if on else ()):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        return out

    def test_add_subscription_says_it_is_off_until_it_has_models(self):
        code, out, err = with_stdin(SECRET + "\n", run_cli, self.root, "squad-config", "account", "add", "x",
                                    "--kind", "subscription", "--secret", "-")
        self.assertEqual(code, 0, err)
        self.assertIn("x is off until it has models and is enabled", out)

    def test_add_with_stdin_secret_shows_only_hint(self):
        # Catches: the secret echoed by add/show, or not read from stdin at all.
        added = self.add_x()
        self.assertNotIn(SECRET, json.dumps(added))
        code, out, err = run_cli(self.root, "squad-config", "show", "--json")
        self.assertEqual(code, 0, err)
        self.assertNotIn(SECRET, out)
        account = json.loads(out)["accounts"][0]
        self.assertEqual((account["name"], account["secret_hint"], account["has_secret"]), ("x", "...2345", True))
        self.assertNotIn(SECRET, run_cli(self.root, "squad-config", "account", "list")[1])

    def test_account_secret_prints_exactly_the_secret(self):
        self.add_x()
        code, out, _ = run_cli(self.root, "squad-config", "account", "secret", "x")
        self.assertEqual((code, out), (0, SECRET + "\n"))
        self.assertEqual(run_cli_json(self.root, "squad-config", "account", "secret", "x"), {"secret": SECRET})

    def test_secret_in_argv_refused(self):
        # Catches: a secret accepted on the command line, where ps and shell history see it.
        code, out, err = run_cli(self.root, "squad-config", "account", "add", "x", "--kind", "subscription",
                                 "--secret", "sk-abc")
        self.assertEqual(code, 1)
        self.assertNotIn("sk-abc", out + err)
        self.assertEqual(run_cli_json(self.root, "squad-config", "show")["accounts"], [])

    def test_empty_stdin_secret_refused(self):
        # Catches: an empty pipe silently clearing the stored secret.
        self.add_x()
        code, _, err = with_stdin("", run_cli, self.root, "squad-config", "account", "edit", "x", "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("stdin was empty", err)
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")

    def test_stdin_secret_cleaned(self):
        # Catches: a BOM or CRLF from a Windows pipe kept in the secret, or a non-latin-1 one stored.
        with_stdin("\ufeffsk-abc12345\r\n", run_cli_json, self.root, "squad-config", "account", "add", "x",
                   "--kind", "subscription", "--secret", "-")
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")
        code, _, err = with_stdin("tok\u2028x", run_cli, self.root, "squad-config", "account", "edit", "x",
                                  "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("secret has a character that cannot go in an HTTP header", err)
        code, _, err = with_stdin("\ufeff\n", run_cli, self.root, "squad-config", "account", "edit", "x",
                                  "--secret", "-")
        self.assertEqual(code, 1)
        self.assertIn("stdin was empty", err)
        self.assertEqual(run_cli(self.root, "squad-config", "account", "secret", "x")[1], SECRET + "\n")

    def test_profile_account_none_unpins(self):
        # Catches: `--account none` taken as an account named "none".
        self.add_x()
        run_cli_json(self.root, "squad-config", "profile", "add", "p", "--role", "engineer", "--model", "sonnet",
                     "--effort", "low", "--account", "none")
        run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "x")
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "none")
        self.assertIsNone(out["account"])
        run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--account", "x")
        self.assertIsNone(run_cli_json(self.root, "squad-config", "profile", "edit", "p", "--no-account")["account"])

    def test_profile_edit_disable_enable(self):
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        for p in ("engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--disable")
        self.assertFalse(out["enabled"])
        lines = run_cli(self.root, "squad-config", "profile", "list")[1].splitlines()
        self.assertIn("engineer", [ln.split()[0] for ln in lines if ln.endswith("  off")])
        self.assertEqual(sum(ln.startswith("engineer  ") and ln.endswith("  off") for ln in lines), 1)
        out = run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        self.assertTrue(out["enabled"])
        self.assertFalse(any(ln.startswith("engineer  ") and ln.endswith("  off")
                             for ln in run_cli(self.root, "squad-config", "profile", "list")[1].splitlines()))

    def test_account_models_add_and_fast(self):
        run_cli_json(self.root, "squad-config", "account", "add", "x", "--kind", "api", "--protocol",
                     "anthropic-messages", "--auth-header", "x-api-key")
        out = run_cli_json(self.root, "squad-config", "account", "models", "x", "--add", "a", "--add", "b",
                           "--fast", "a")
        self.assertEqual((out["models"], out["fast_model"]), (["a", "b"], "a"))
        out = run_cli_json(self.root, "squad-config", "account", "models", "x", "--no-fast")
        self.assertIsNone(out["fast_model"])

    def test_account_edit_move_rest_remove(self):
        self.add_x(on=False)
        run_cli_json(self.root, "squad-config", "account", "add", "y", "--kind", "subscription")
        run_cli_json(self.root, "squad-config", "account", "models", "y", "--add", "sonnet", "--add", "opus", "--add", "haiku")
        run_cli_json(self.root, "squad-config", "account", "edit", "y", "--enable")
        for p in ("engineer", "engineer-deep", "reviewer", "reviewer-medium", "engineer-low"):
            run_cli_json(self.root, "squad-config", "profile", "edit", p, "--enable")
        run_cli_json(self.root, "squad-config", "account", "move", "y", "1")
        run_cli_json(self.root, "squad-config", "account", "edit", "x", "--disable", "--rename", "z")
        run_cli_json(self.root, "squad-config", "account", "rest", "y", "--until", "2026-12-07T12:00:00Z",
                     "--error", "limit")
        accounts = run_cli_json(self.root, "squad-config", "account", "list")
        self.assertEqual([(a["name"], a["priority"], a["enabled"]) for a in accounts],
                         [("y", 1, True), ("z", 2, False)])
        self.assertEqual(accounts[0]["resting_until"], "2026-12-07T12:00:00.000Z")
        run_cli_json(self.root, "squad-config", "account", "remove", "z")
        self.assertEqual([a["name"] for a in run_cli_json(self.root, "squad-config", "account", "list")], ["y"])

    def test_set_and_profiles(self):
        run_cli_json(self.root, "squad-config", "set", "quota_threshold", "80")
        run_cli_json(self.root, "squad-config", "profile", "add", "fast", "--role", "engineer", "--model", "haiku",
                     "--effort", "low")
        run_cli_json(self.root, "squad-config", "profile", "edit", "fast", "--effort", "high")
        shown = run_cli_json(self.root, "squad-config", "show")
        self.assertEqual(shown["settings"]["quota_threshold"], 80)
        self.assertIn(("fast", "haiku", "high"), [(p["name"], p["model"], p["effort"]) for p in shown["profiles"]])
        run_cli_json(self.root, "squad-config", "profile", "remove", "fast")
        self.assertNotIn("fast", [p["name"] for p in run_cli_json(self.root, "squad-config", "profile", "list")])
        self.assertEqual(run_cli(self.root, "squad-config", "set", "max_parallel", "0")[0], 1)
        run_cli_json(self.root, "squad-config", "set", "quota_refresh_minutes", "0")
        self.assertEqual(run_cli_json(self.root, "squad-config", "show")["settings"]["quota_refresh_minutes"], 0)

    def test_pick_without_account_is_quota_exit_1(self):
        run_cli_json(self.root, "squad-config", "profile", "edit", "engineer", "--enable")
        code, _, err = run_cli(self.root, "squad-config", "pick", "engineer")
        self.assertEqual(code, 1)
        self.assertIn("quota:", err)

    def test_pick_returns_account(self):
        self.add_x()
        out = run_cli_json(self.root, "squad-config", "pick", "engineer")
        self.assertEqual((out["account"], out["model"], out["kind"]), ("x", "sonnet", "subscription"))
        self.assertEqual(out["level"], "medium")
        self.assertNotIn(SECRET, json.dumps(out))

    def test_pick_by_role_and_level(self):
        # Catches: omi-squad unable to ask for a level's profile from the CLI, or a bad call accepted.
        self.add_x()
        out = run_cli_json(self.root, "squad-config", "pick", "--role", "reviewer", "--level", "medium")
        self.assertEqual((out["profile"], out["level"], out["account"]), ("reviewer-medium", "medium", "x"))
        code, _, err = run_cli(self.root, "squad-config", "pick", "--role", "engineer", "--level", "high")
        self.assertEqual(code, 0, err)
        self.assertEqual(run_cli_json(self.root, "squad-config", "pick", "--role", "engineer", "--level", "low")["level"],
                         "low")
        run_cli_json(self.root, "squad-config", "profile", "remove", "engineer-low")
        code, _, err = run_cli(self.root, "squad-config", "pick", "--role", "engineer", "--level", "low")
        self.assertEqual(code, 1)
        self.assertIn("quota: no engineer profile of level low can run", err)
        for args in ((), ("--role", "engineer"), ("engineer", "--role", "engineer", "--level", "low")):
            code, _, err = run_cli(self.root, "squad-config", "pick", *args)
            self.assertEqual(code, 1, args)
            self.assertNotIn("quota:", err)

    def test_profile_level_and_move(self):
        # Catches: --level or `profile move` missing from the CLI.
        run_cli_json(self.root, "squad-config", "profile", "add", "a", "--role", "engineer", "--model", "haiku",
                     "--effort", "low", "--level", "low")
        run_cli_json(self.root, "squad-config", "profile", "add", "b", "--role", "engineer", "--model", "haiku",
                     "--effort", "low", "--level", "low")
        out = run_cli_json(self.root, "squad-config", "profile", "move", "b", "1")
        self.assertEqual([(p["name"], p["position"]) for p in out if p["level"] == "low"], [("b", 1), ("engineer-low", 2), ("a", 3)])
        edited = run_cli_json(self.root, "squad-config", "profile", "edit", "a", "--level", "high")
        self.assertEqual((edited["level"], edited["position"]), ("high", 2))
        code, out, _ = run_cli(self.root, "squad-config", "profile", "list")
        self.assertIn("b  engineer  low #1", out)

    def test_agent_run_account_round_trips(self):
        run_cli(self.root, "add", "task", "A")
        run_cli_json(self.root, "agent-run", "start", "OMI-1", "--account", "default")
        self.assertEqual(run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"][0]["account"], "default")


class ImportSetting(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name, WORKSPACE_SETTING)
        self.file = self.root / ".omi/omi-setting.json"

    def tearDown(self):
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
        default = next(p for p in sc.DEFAULT_PROFILES if p["name"] == "engineer-deep")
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


if __name__ == "__main__":
    unittest.main()
