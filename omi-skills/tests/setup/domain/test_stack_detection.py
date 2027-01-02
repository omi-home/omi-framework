"""stack_detection: pure stack and database decisions over file names and texts."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.domain.stack_detection import _database, _package_of_tools, _stack_of  # noqa: E402


class StackDetection(unittest.TestCase):
    def test_stack_of_flags_a_backend_sharing_a_folder_with_web(self):
        # Catches: a react app silently dropped because a backend was found in the same folder.
        self.assertEqual(_stack_of({"go.mod", "package.json"}, {"dependencies": {"react": "19"}}, False),
                         ("go", "also a react app in the same folder; one stack per path, move it or add it by hand"))

    def test_database_rejects_two_drivers_but_accepts_one(self):
        # Catches: a guessed engine when both drivers are present; a missed engine when one is present.
        self.assertEqual(_database("psycopg pyodbc"),
                         (None, "drivers for both postgres and mssql; set 'database' by hand"))
        self.assertEqual(_database("require github.com/jackc/pgx/v5 v5"), ("postgres", ""))

    def test_stack_of_typescript_from_dev_dependency(self):
        # Catches: a TypeScript API hidden when `typescript` is only in devDependencies.
        self.assertEqual(_stack_of({"package.json"},
                                   {"dependencies": {"hono": "4"},
                                    "devDependencies": {"typescript": "5"}}, False),
                         ("typescript", ""))

    def test_stack_of_typescript_from_tsconfig(self):
        # Catches: a TypeScript API relying on tsconfig.json with no typescript dependency missed.
        self.assertEqual(_stack_of({"package.json", "tsconfig.json"},
                                   {"dependencies": {"express": "4"}}, False),
                         ("typescript", ""))

    def test_stack_of_react_wins_over_typescript(self):
        # Catches: a React app registered as typescript because it also has a typescript dependency.
        self.assertEqual(_stack_of({"package.json"},
                                   {"dependencies": {"react": "19", "typescript": "5"}}, False),
                         ("react", ""))

    def test_stack_of_javascript_package_left_out(self):
        # Catches: a plain JavaScript API proposed as a stack.
        self.assertEqual(_stack_of({"package.json"}, {"dependencies": {"express": "4"}}, False),
                         (None, "package.json without react or next"))

    def test_stack_of_package_workspace_left_out(self):
        # Catches: a workspace root proposed as an app, hiding the packages below it.
        for files, pkg in (({"package.json"}, {"workspaces": ["packages/*"]}),
                           ({"package.json", "pnpm-workspace.yaml"}, {"dependencies": {"hono": "4"}})):
            with self.subTest(files=files, pkg=pkg):
                self.assertEqual(_stack_of(files, pkg, False),
                                 (None, "the root of a package workspace, not an app"))

    def test_stack_of_next_keeps_its_stack_with_pnpm_workspace_settings(self):
        # Catches: a Next.js app with a pnpm-workspace.yaml holding only settings left out.
        self.assertEqual(_stack_of({"package.json", "pnpm-workspace.yaml"},
                                   {"dependencies": {"next": "15", "react": "19"}}, False),
                         ("nextjs", ""))

    def test_stack_of_react_keeps_its_stack_with_workspaces(self):
        # Catches: a React root app with a workspaces field left out.
        self.assertEqual(_stack_of({"package.json"},
                                   {"workspaces": ["packages/*"], "dependencies": {"react": "19"}}, False),
                         ("react", ""))

    def test_stack_of_typescript_with_workspaces_is_left_out(self):
        # Catches: a TypeScript workspace root proposed as an app.
        self.assertEqual(_stack_of({"package.json"},
                                   {"workspaces": ["packages/*"],
                                    "devDependencies": {"typescript": "5"}}, False),
                         (None, "the root of a package workspace, not an app"))

    def test_stack_of_web_framework_without_a_stack_left_out(self):
        # Catches: a front-end framework with no omi stack registered as a TypeScript API.
        for dep in ("vue", "svelte", "@angular/core", "solid-js", "astro", "nuxt"):
            with self.subTest(dep=dep):
                self.assertEqual(_stack_of({"package.json"},
                                           {"dependencies": {dep: "1", "typescript": "5"}}, False),
                                 (None, "package.json of a web framework that has no stack"))

    def test_stack_of_flags_typescript_sharing_a_folder_with_go(self):
        # Catches: a TypeScript API silently dropped when it shares a folder with a backend.
        self.assertEqual(_stack_of({"go.mod", "package.json", "tsconfig.json"},
                                   {"dependencies": {"hono": "4"}}, False),
                         ("go", "also a typescript app in the same folder; "
                                "one stack per path, move it or add it by hand"))

    def test_package_of_tools_needs_no_dependencies_no_src_and_app_below(self):
        # Catches: the tools rule firing on an app, on a folder with src/, or on a lone package.
        pkg = {"devDependencies": {"typescript": "5", "eslint": "9"}}
        self.assertTrue(_package_of_tools(pkg, False, True))
        self.assertTrue(_package_of_tools({"dependencies": {}}, False, True))
        self.assertFalse(_package_of_tools({"dependencies": {"hono": "4"}}, False, True))
        self.assertFalse(_package_of_tools(pkg, True, True))
        self.assertFalse(_package_of_tools(pkg, False, False))

    def test_stack_of_tools_package_left_out(self):
        # Catches: a tools package.json registered as a TypeScript API.
        self.assertEqual(_stack_of({"package.json"}, {"devDependencies": {"typescript": "5"}}, False, True),
                         (None, "a package.json of tools, with the apps below it"))

    def test_stack_of_backend_wins_over_tools_package(self):
        # Catches: the tools rule hiding a backend sharing a folder with a tools package.json.
        for marker, stack in (("go.mod", "go"), ("pyproject.toml", "python")):
            with self.subTest(marker=marker):
                self.assertEqual(_stack_of({marker, "package.json"},
                                           {"devDependencies": {"typescript": "5"}}, False, True),
                                 (stack, "also a typescript app in the same folder; "
                                         "one stack per path, move it or add it by hand"))


if __name__ == "__main__":
    unittest.main()
