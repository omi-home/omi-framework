"""The gate's verify commands: only the repo's apps, and only commands covering the task's files."""
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_squad.pipeline.domain.verify_commands import _verify_commands, browser_command, touches_web
from omi_squad.shared.domain.squad import Squad


def squad(apps) -> Squad:
    return Squad(root=Path("/ws"), base_branch="develop", max_parallel=1, max_attempts=3, gate_slots=1,
                 profiles={}, apps=apps, label="ws")


REPOS = {"sandbox/api": "sandbox/api", "sandbox/web": "sandbox/web"}


class VerifyCommands(unittest.TestCase):
    def test_other_repos_apps_are_left_out(self):
        sq = squad([{"path": "sandbox/api", "verify": ["test-api"]}, {"path": "sandbox/web", "verify": ["test-web"]}])
        self.assertEqual(_verify_commands(sq, "sandbox/api", REPOS.get), ([("sandbox/api", "test-api")], []))

    def test_files_keep_only_covering_commands(self):
        sq = squad([{"path": "sandbox/api", "verify": [{"run": "test-a", "paths": ["a.go"]},
                                                         {"run": "test-web", "paths": ["web"]}, "always"]}])
        selected, skipped = _verify_commands(sq, "sandbox/api", REPOS.get, ["a.go"])
        self.assertEqual(selected, [("sandbox/api", "test-a"), ("sandbox/api", "always")])
        self.assertEqual(skipped, ["test-web"])



class BrowserCommands(unittest.TestCase):
    def test_web_folder_triggers_browser(self):
        self.assertTrue(touches_web(["omi-board/scripts/omi_board/web/main.js"]))
        self.assertTrue(touches_web(["web/main.js"]))
        self.assertTrue(touches_web(["web"]))
        self.assertTrue(touches_web(["sandbox/web/x.js"]))

    def test_other_paths_do_not_trigger_browser(self):
        # Catches: a `web` substring in an unrelated folder/name pulling in the slow browser image.
        self.assertFalse(touches_web(["a.go"]))
        self.assertFalse(touches_web(["webapp/main.js"]))
        self.assertFalse(touches_web(["my-web/main.js"]))
        self.assertFalse(touches_web([]))

    def test_browser_command_sets_env_and_log(self):
        # Catches: a browser step passing because playwright is absent (env unset) or its output
        # landing in the app's verify log where nobody looks.
        cmd, log = browser_command("page_smoke.browser.mjs")
        self.assertIn("OMI_GATE_BROWSER=1", cmd)
        self.assertIn("page_smoke.browser.mjs", cmd)
        self.assertIn("node --test", cmd)
        self.assertEqual(log, "gate-browser-page_smoke.log")

    def test_two_browser_files_get_two_logs(self):
        # Catches: every browser file writing the same gate-browser.log, the second overwriting the first (F-140).
        logs = [browser_command(f)[1] for f in ("a/web/page_smoke.browser.mjs", "b/web/page_smoke.browser.mjs")]
        self.assertEqual(logs, ["gate-browser-a-web-page_smoke.log", "gate-browser-b-web-page_smoke.log"])

    def test_dash_and_slash_in_a_path_get_two_logs(self):
        # Catches: `a-b/x` and `a/b-x` both writing gate-browser-a-b-x.log (F-197).
        logs = [browser_command(f)[1] for f in ("a-b/x.browser.mjs", "a/b-x.browser.mjs")]
        self.assertEqual(logs, ["gate-browser-a--b-x.log", "gate-browser-a-b--x.log"])


if __name__ == "__main__":
    unittest.main()
