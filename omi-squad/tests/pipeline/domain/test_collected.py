"""collected: a new test file is covered when a verify token is a folder above it, a matching glob, or `./...`."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.collected import uncollected

WEB_FILE = "omi-board/tests/web/board/x.test.mjs"
WEB_APP = "omi-framework"


class Uncollected(unittest.TestCase):
    def test_web_glob_without_double_star_misses_nested_file(self):
        # Catches: `node --test omi-board/tests/web/*.test.mjs` passing the gate while board/x.test.mjs never runs.
        self.assertEqual(uncollected([WEB_FILE], [(WEB_APP, "node --test omi-board/tests/web/*.test.mjs")]),
                         [WEB_FILE])

    def test_web_glob_with_double_star_covers_nested_file(self):
        self.assertEqual(uncollected([WEB_FILE], [(WEB_APP, "node --test 'omi-board/tests/web/**/*.test.mjs'")]), [])

    def test_pytest_folder_token_covers(self):
        self.assertEqual(uncollected(["omi-squad/tests/pipeline/domain/test_x.py"],
                                     [("omi-framework", "python3 -m pytest omi-squad/tests")]), [])

    def test_go_all_packages_cover(self):
        self.assertEqual(uncollected(["api/internal/x_test.go"], [("api", "go test ./...")]), [])

    def test_dotnet_default_covers(self):
        self.assertEqual(uncollected(["app/FooTests.cs"], [("app", "dotnet test")]), [])

    def test_command_with_no_path_token_covers_its_kind(self):
        self.assertEqual(uncollected([WEB_FILE], [(WEB_APP, "node --test")]), [])

    def test_command_for_other_kind_with_no_path_token_does_not_cover(self):
        # A pytest command with no path token discovers python files only, not a web test file.
        self.assertEqual(uncollected([WEB_FILE], [(WEB_APP, "python3 -m pytest")]), [WEB_FILE])

    def test_token_is_folder_above_file(self):
        self.assertEqual(uncollected(["api/x/x_test.go"], [("api", "go test ./x")]), [])

    def test_exact_file_token_covers(self):
        self.assertEqual(uncollected([WEB_FILE], [(WEB_APP, f"node --test {WEB_FILE}")]), [])

    def test_sibling_glob_does_not_cover(self):
        # Catches: a glob that matches a sibling folder being read as covering this file's folder.
        self.assertEqual(uncollected(["omi-board/tests/web/x.test.mjs"],
                                     [(WEB_APP, "node --test omi-board/tests/other/*.test.mjs")]),
                         ["omi-board/tests/web/x.test.mjs"])

    def test_app_above_repo_file_is_not_a_path(self):
        # A repo-relative app (`omi-board` in repo `omi-framework`) with a slash token: the token is
        # app-relative, so `tests/x` covers `omi-board/tests/x/test_a.py`. Fails if the app path is
        # passed workspace-relative (`omi-framework/omi-board`) instead of repo-relative.
        self.assertEqual(uncollected(["omi-board/tests/x/test_a.py"],
                                     [("omi-board", "python3 -m pytest tests/x")]), [])

    def test_pytest_s_flag_keeps_folder_token(self):
        # Catches: `pytest -s <folder>` dropping the folder token (`-s` takes no value), so the
        # command counts as covering every `.py` file and a missed stop slips through. With the
        # token kept, `other/tests` covers only that tree, not `app/tests`.
        self.assertEqual(uncollected(["app/tests/test_a.py"],
                                     [("app", "python3 -m pytest -s other/tests")]),
                         ["app/tests/test_a.py"])

    def test_script_path_covers_its_kind_files(self):
        # Catches: `scripts/run_tests.sh` counted as a path token, so tests/test_x.py looked uncollected.
        self.assertEqual(uncollected(["tests/test_x.py"], [("app", "./scripts/run_tests.sh")]), [])

    def test_chained_command_second_part_covers(self):
        # Catches: a chained command judged by its first runner only, so the node part never covers.
        self.assertEqual(uncollected(["tests/web/a.test.mjs"],
                                     [("app", "python3 -m pytest tests && node --test 'tests/web/**/*.test.mjs'")]),
                         [])

    def test_cd_prefix_part_does_not_cover(self):
        # Catches: a runner-less chain part (`cd app`) covering every file, so a pytest part
        # limited to `other/tests` never flags tests/test_a.py.
        self.assertEqual(uncollected(["tests/test_a.py"],
                                     [("", "cd app && python3 -m pytest other/tests")]),
                         ["tests/test_a.py"])

    def test_glob_without_test_suffix_is_a_path_token(self):
        # Catches: `other/**` (kind None) dropping out as a path token, so the pytest command
        # counts as tokenless and covers tests/test_a.py it never collects.
        self.assertEqual(uncollected(["tests/test_a.py"],
                                     [("", "python3 -m pytest 'other/**'")]),
                         ["tests/test_a.py"])

    def test_result_keeps_input_order(self):
        files = [WEB_FILE, "b/tests/test_b.py", "a/tests/test_a.py"]
        self.assertEqual(uncollected(files, []), files)

    def test_no_commands_means_every_new_test_file_uncollected(self):
        self.assertEqual(uncollected([WEB_FILE], []), [WEB_FILE])


if __name__ == "__main__":
    unittest.main()
