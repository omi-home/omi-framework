"""The gate's verify commands: only the repo's apps, and only commands covering the task's files."""
import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_squad.pipeline.domain.verify_commands import (_verify_commands, browser_command, related_command,
                                                       touches_web)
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



class RelatedCommands(unittest.TestCase):
    RELATED = ("python3 -m pytest -q {tests}", "omi-squad/tests/**/test_*.py")

    def _command(self, files=(), change_files=(), deleted=(), app="omi-framework", repo="omi-framework",
                 related=RELATED):
        return related_command(app, repo, related, list(files), {"files": list(change_files),
                                                                 "deleted": list(deleted)})

    def test_two_matching_files_and_one_of_another_suite(self):
        # Catches: a related command running outside the task's tests, or not sorted.
        self.assertEqual(self._command(
            files=["omi-squad/tests/shared/domain/test_squad.py", "omi-board/tests/test_board.py",
                   "omi-squad/tests/pipeline/use_cases/test_gate.py"],
            change_files=["omi-squad/tests/shared/domain/test_squad.py", "omi-board/tests/test_board.py",
                          "omi-squad/tests/pipeline/use_cases/test_gate.py"]),
            "python3 -m pytest -q omi-squad/tests/pipeline/use_cases/test_gate.py "
            "omi-squad/tests/shared/domain/test_squad.py")

    def test_double_star_matches_no_folder(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_root.py"]),
                         "python3 -m pytest -q omi-squad/tests/test_root.py")

    def test_a_changed_test_the_files_do_not_list(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_a.py"],
                                       change_files=["omi-squad/tests/test_a.py", "omi-squad/tests/test_b.py"]),
                         "python3 -m pytest -q omi-squad/tests/test_a.py omi-squad/tests/test_b.py")

    def test_no_test_matches(self):
        self.assertEqual(self._command(files=["omi-squad/README.md"],
                                       change_files=["omi-squad/scripts/omi_squad/shared/domain/squad.py"]), "")

    def test_a_tests_helper_in_the_change_runs_the_whole_command(self):
        # Catches: a changed conftest, helper or fixture silently skipped because no test file matched.
        self.assertEqual(self._command(files=["omi-squad/tests/test_a.py"],
                                       change_files=["omi-squad/tests/test_a.py", "omi-squad/tests/conftest.py"]), None)
        self.assertEqual(self._command(deleted=["omi-squad/tests/shared/helpers.py"]), None)

    def test_a_folder_in_files_runs_the_whole_command(self):
        # Catches: a folder of tests in Files being dropped instead of running the whole suite.
        self.assertEqual(self._command(files=["omi-squad/tests/e2e/"]), None)

    def test_a_listed_test_the_change_deletes(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_a.py", "omi-squad/tests/test_b.py"],
                                       change_files=["omi-squad/tests/test_b.py"],
                                       deleted=["omi-squad/tests/test_a.py"]),
                         "python3 -m pytest -q omi-squad/tests/test_b.py")

    def test_a_listed_test_not_on_the_branch_is_still_named(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_gone.py"]),
                         "python3 -m pytest -q omi-squad/tests/test_gone.py")

    def test_a_path_with_a_space_is_quoted(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_a b.py"]),
                         "python3 -m pytest -q 'omi-squad/tests/test_a b.py'")

    def test_paths_are_relative_to_the_app_folder(self):
        self.assertEqual(self._command(files=["omi-squad/tests/test_a.py"], app="omi-framework/omi-squad",
                                       related=("pytest -q {tests}", "tests/**/test_*.py")),
                         "pytest -q tests/test_a.py")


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
