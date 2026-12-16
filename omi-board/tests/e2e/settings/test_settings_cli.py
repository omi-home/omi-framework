"""`squad-config set`/`show` through the CLI, end to end."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json


class SettingsCli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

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

    def test_agent_run_account_round_trips(self):
        run_cli(self.root, "add", "task", "A")
        run_cli_json(self.root, "agent-run", "start", "OMI-1", "--account", "default")
        self.assertEqual(run_cli_json(self.root, "agent-run", "list", "OMI-1")["runs"][0]["account"], "default")


if __name__ == "__main__":
    unittest.main()
