"""detect: app, stack, database and verify-command detection, through the project-tree port."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.project_tree import ProjectTree  # noqa: E402
from omi_skills.setup.use_cases.detect import detect  # noqa: E402


class Detect(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.tree = ProjectTree()

    def tearDown(self):
        self._tmp.cleanup()

    def test_go_postgres_and_next_web(self):
        # Catches: a stack, driver or test command not read from the files that prove it.
        root = make_project(self.tmp, None, {
            "api/go.mod": "module x\nrequire github.com/jackc/pgx/v5 v5.0.0\n",
            "api/migrations/0001.sql": "",
            "api/internal/orders/orders_test.go": "",
            "web/package.json": json.dumps({"dependencies": {"next": "15", "react": "19"},
                                            "scripts": {"test": "vitest"}}),
            "tools/package.json": json.dumps({"dependencies": {"lodash": "4"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [
            {"path": "api", "stack": "go", "database": "postgres", "verify": ["go test ./..."]},
            {"path": "web", "stack": "nextjs", "verify": ["npm test"]},
        ])
        self.assertEqual(result["config"]["verify"], [])
        self.assertIn("tools: left out (package.json without react or next)", result["notes"])

    def test_architecture_on_for_empty_go_and_fresh_next(self):
        # Catches: a new project left without the architecture rules.
        go = make_project(self.tmp, None, {"api/go.mod": "module x\n", "api/internal/platform/db.go": ""})
        self.assertTrue(detect(go, self.tree)["config"]["architecture"])
        with tempfile.TemporaryDirectory() as t:
            web = make_project(t, None, {"web/package.json": json.dumps({"dependencies": {"next": "15"}}),
                                         "web/app/page.tsx": ""})
            self.assertTrue(detect(web, self.tree)["config"]["architecture"])

    def test_architecture_on_for_an_empty_project(self):
        # Catches: a project that opts in before its first app left without the architecture rules.
        config = detect(make_project(self.tmp, None, {}), self.tree)["config"]
        self.assertEqual(config, {"apps": [], "verify": [], "mode": "block", "architecture": True})

    def test_architecture_off_with_note_when_features_exist(self):
        # Catches: rules turned on over an existing project without asking.
        root = make_project(self.tmp, None, {"api/go.mod": "module x\n", "api/internal/orders/service.go": ""})
        result = detect(root, self.tree)
        self.assertNotIn("architecture", result["config"])
        self.assertIn("architecture rules are off: the project has features already; ask whether to turn them on",
                      result["notes"])

    def test_architecture_absent_for_database_only(self):
        root = make_project(self.tmp, None, {"database/shop_db/public/tables/x.sql": ""})
        result = detect(root, self.tree)
        self.assertNotIn("architecture", result["config"])
        self.assertEqual(result["notes"], [])

    def test_architecture_off_for_csproj_only_app_with_features(self):
        # Catches: a lone dotnet project with Features/ treated as new.
        root = make_project(self.tmp, None, {"Shop/Shop.csproj": "<Project />",
                                             "Shop/Features/Orders/OrderService.cs": ""})
        result = detect(root, self.tree)
        self.assertNotIn("architecture", result["config"])
        self.assertTrue(any("architecture rules are off" in n for n in result["notes"]))

    def test_detect_sqlproj_is_not_an_app(self):
        # Catches: a SQL Server project proposed while only PostgreSQL projects are supported.
        root = make_project(self.tmp, None, {"database/ShopDb/ShopDb.sqlproj": "<Project />",
                                             "database/ShopDb/dbo/Tables/Customers.sql": ""})
        self.assertEqual(detect(root, self.tree)["config"]["apps"], [])

    def test_detect_postgres_project(self):
        root = make_project(self.tmp, None, {"database/shop_db/public/tables/x.sql": "",
                                             "database/shop_db/schema.sql": ""})
        self.assertEqual(detect(root, self.tree)["config"]["apps"],
                         [{"path": "database/shop_db", "stack": "database", "database": "postgres"}])

    def test_nested_same_stack_is_one_app(self):
        # Catches: every csproj of a solution proposed as its own app.
        root = make_project(self.tmp, None, {
            "Shop.sln": "",
            "src/Shop.Api/Shop.Api.csproj": '<PackageReference Include="Npgsql" />',
            "src/Shop.Api/Migrations/x.cs": "",
        })
        apps = detect(root, self.tree)["config"]["apps"]
        self.assertEqual(apps, [{"path": ".", "stack": "dotnet", "database": "postgres"}])

    def test_custom_migrations_folder_and_ambiguous_db(self):
        # Catches: migrations in a non-default folder going unchecked; a guessed database.
        root = make_project(self.tmp, None, {
            "a/go.mod": "require github.com/jackc/pgx/v5 v5\n",
            "a/db/migrations/0001.sql": "",
            "b/requirements.txt": "psycopg\npyodbc\n",
            "b/app.py": "",
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"][0], {"path": "a", "stack": "go", "database": "postgres",
                                                       "migrations": "db/migrations"})
        self.assertEqual(result["config"]["apps"][1], {"path": "b", "stack": "python"})
        self.assertTrue(any("both postgres and mssql" in n for n in result["notes"]))

    def test_detect_per_app_verify(self):
        # Catches: test commands that only work from the workspace root, or a verify key on an app without tests.
        root = make_project(self.tmp, None, {"api/go.mod": "", "api/x_test.go": "", "web/package.json":
            json.dumps({"devDependencies": {"react": "19"}, "scripts": {"test": "vitest"}}), "svc/pyproject.toml": ""})
        cfg = detect(root, self.tree)["config"]
        self.assertEqual(cfg["verify"], [])
        self.assertEqual({a["path"]: a.get("verify") for a in cfg["apps"]},
                         {"api": ["go test ./..."], "web": ["npm test"], "svc": None})

    def test_layouts_reviewers_found_wrong(self):
        # Catches: Flask-Migrate reported ambiguous; .tox/node_modules hits; mkdocs requirements.txt
        # taken for an app; null dependencies crashing; unquoted paths with spaces.
        root = make_project(self.tmp, None, {
            "svc/requirements.txt": "psycopg2\n", "svc/app.py": "",
            "svc/migrations/versions/001.py": "", "svc/tests/test_a.py": "",
            "svc/.tox/py/site-packages/django/migrations/x.py": "",
            "docs/requirements.txt": "mkdocs\n",
            "my web/package.json": json.dumps({"dependencies": None, "devDependencies": {"react": "19"},
                                               "scripts": {"test": "vitest"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [
            {"path": "my web", "stack": "react", "verify": ["npm test"]},
            {"path": "svc", "stack": "python", "database": "postgres", "migrations": "migrations/versions",
             "verify": ["python3 -m pytest -n 10 --dist worksteal -q -p no:cacheprovider"]},
        ])

    def test_python_verify_notes_xdist(self):
        # Catches: a proposed parallel verify the user cannot run because pytest-xdist is missing.
        root = make_project(self.tmp, None, {"svc/pyproject.toml": "", "svc/test_a.py": ""})
        notes = detect(root, self.tree)["notes"]
        self.assertTrue(any("svc: verify uses pytest-xdist: install pytest and pytest-xdist>=3.2" in n
                            for n in notes), notes)

    def test_backend_and_web_in_one_folder_is_noted(self):
        # Catches: a react app silently dropped when it shares a folder with a backend.
        root = make_project(self.tmp, None, {
            "pyproject.toml": "", "package.json": json.dumps({"dependencies": {"react": "19"}})})
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [{"path": ".", "stack": "python"}])
        self.assertTrue(any("also a react app" in n for n in result["notes"]))

    def test_detect_typescript_api_and_verify(self):
        # Catches: a Hono/TypeScript API registered as react or left out, or missing its npm test verify.
        root = make_project(self.tmp, None, {
            "api/package.json": json.dumps({"dependencies": {"hono": "4"},
                                            "devDependencies": {"typescript": "5"},
                                            "scripts": {"test": "vitest"}}),
            "api/src/entry/index.ts": "",
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"],
                         [{"path": "api", "stack": "typescript", "verify": ["npm test"]}])
        self.assertEqual(result["notes"], [])

    def test_detect_typescript_from_tsconfig_without_dependency(self):
        # Catches: an Express TypeScript app with its config in tsconfig.json left out.
        root = make_project(self.tmp, None, {
            "api/package.json": json.dumps({"dependencies": {"express": "4"}}),
            "api/tsconfig.json": "{}",
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [{"path": "api", "stack": "typescript"}])
        self.assertIn("api: no tests found, no verify command", result["notes"])

    def test_detect_react_with_typescript_stays_react(self):
        # Catches: a React app with a typescript dependency proposed as a TypeScript API.
        root = make_project(self.tmp, None, {
            "web/package.json": json.dumps({"dependencies": {"react": "19", "typescript": "5"}})})
        self.assertEqual(detect(root, self.tree)["config"]["apps"], [{"path": "web", "stack": "react"}])

    def test_detect_workspace_root_left_out_but_packages_below_found(self):
        # Catches: a monorepo root proposed as one app instead of the packages inside it.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"private": True, "workspaces": ["packages/*"],
                                        "devDependencies": {"typescript": "5"}}),
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n",
            "packages/api/package.json": json.dumps({"dependencies": {"hono": "4"},
                                                      "devDependencies": {"typescript": "5"},
                                                      "scripts": {"test": "vitest"}}),
            "packages/web/package.json": json.dumps({"dependencies": {"react": "19"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [
            {"path": "packages/api", "stack": "typescript", "verify": ["npm test"]},
            {"path": "packages/web", "stack": "react"},
        ])
        self.assertIn(".: left out (the root of a package workspace, not an app)", result["notes"])

    def test_detect_pnpm_workspace_without_workspaces_key(self):
        # Catches: a pnpm root with no `workspaces` key proposed as one app.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"dependencies": {"hono": "4", "typescript": "5"}}),
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n",
            "packages/api/package.json": json.dumps({"dependencies": {"hono": "4", "typescript": "5"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual([a["path"] for a in result["config"]["apps"]], ["packages/api"])
        self.assertIn(".: left out (the root of a package workspace, not an app)", result["notes"])

    def test_detect_web_framework_without_a_stack_left_out(self):
        # Catches: a Vue/Svelte/Angular/Solid/Astro/Nuxt app registered as a TypeScript API.
        deps = ("vue", "svelte", "@angular/core", "solid-js", "astro", "nuxt")
        files = {f"{dep.replace('@', '').replace('/', '-')}/package.json":
                 json.dumps({"dependencies": {dep: "1", "typescript": "5"}}) for dep in deps}
        root = make_project(self.tmp, None, files)
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [])
        for dep in deps:
            folder = dep.replace("@", "").replace("/", "-")
            self.assertIn(f"{folder}: left out (package.json of a web framework that has no stack)",
                          result["notes"])

    def test_detect_go_app_with_typescript_package_in_the_same_folder(self):
        # Catches: a TypeScript API silently dropped where a backend shares the folder, or a stale note.
        root = make_project(self.tmp, None, {
            "api/go.mod": "module x\n",
            "api/package.json": json.dumps({"dependencies": {"hono": "4", "typescript": "5"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [{"path": "api", "stack": "go"}])
        self.assertIn("api: also a typescript app in the same folder; "
                      "one stack per path, move it or add it by hand", result["notes"])

    def test_detect_last_note_lists_typescript(self):
        # Catches: the no-app note naming only the old stacks.
        root = make_project(self.tmp, None, {})
        self.assertIn("no app of a supported stack found "
                      "(go, python, dotnet, react, nextjs, typescript, database project)",
                      detect(root, self.tree)["notes"][-1])

    def test_detect_tools_root_with_typescript_app_below(self):
        # Catches: a root package.json of tools registered as an app alongside its API.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"devDependencies": {"typescript": "6", "eslint": "9"}}),
            "api/package.json": json.dumps({"dependencies": {"hono": "4"},
                                            "devDependencies": {"typescript": "5"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [{"path": "api", "stack": "typescript"}])
        self.assertIn(".: left out (a package.json of tools, with the apps below it)", result["notes"])

    def test_detect_tools_root_with_web_and_go_apps_below(self):
        # Catches: a tools root proposed as a TypeScript API next to web and Go apps.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"devDependencies": {"typescript": "6", "eslint": "9"}}),
            "web/package.json": json.dumps({"dependencies": {"react": "19"}}),
            "api/go.mod": "module x\n",
        })
        result = detect(root, self.tree)
        self.assertEqual({a["path"]: a["stack"] for a in result["config"]["apps"]},
                         {"web": "react", "api": "go"})
        self.assertIn(".: left out (a package.json of tools, with the apps below it)", result["notes"])

    def test_detect_tools_root_without_apps_below_is_typescript(self):
        # Catches: a lone TypeScript package with no apps below it left out by the tools rule.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"devDependencies": {"typescript": "6", "eslint": "9"}}),
            "tsconfig.json": "{}",
        })
        self.assertEqual(detect(root, self.tree)["config"]["apps"], [{"path": ".", "stack": "typescript"}])

    def test_detect_root_with_dependencies_stays_typescript(self):
        # Catches: an app with dependencies left out because tools sit below it.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"dependencies": {"hono": "4"},
                                        "devDependencies": {"typescript": "6"}}),
            "tools/package.json": json.dumps({"devDependencies": {"eslint": "9"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"][0], {"path": ".", "stack": "typescript"})

    def test_detect_tools_root_with_src_folder_is_typescript(self):
        # Catches: a TypeScript app with only devDependencies and src/ left out by the tools rule.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"devDependencies": {"typescript": "6", "eslint": "9"}}),
            "src/entry/index.ts": "",
            "docs/package.json": json.dumps({"devDependencies": {"mkdocs": "1"}}),
        })
        result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"][0], {"path": ".", "stack": "typescript"})

    def test_detect_tools_root_looks_below_at_any_depth(self):
        # Catches: the tools rule missing a nested app marker beyond the first folder level.
        root = make_project(self.tmp, None, {
            "package.json": json.dumps({"devDependencies": {"typescript": "6"}}),
            "services/api/pyproject.toml": "",
        })
        result = detect(root, self.tree)
        self.assertIn(".: left out (a package.json of tools, with the apps below it)", result["notes"])
        self.assertEqual(result["config"]["apps"], [{"path": "services/api", "stack": "python"}])

    def test_detect_backend_beside_tools_package_keeps_its_stack(self):
        # Catches: the tools rule hiding a Go or Python app beside a package.json of tools.
        for backend_file, stack in (("go.mod", "go"), ("pyproject.toml", "python")):
            with self.subTest(backend_file=backend_file):
                root = make_project(Path(self.tmp) / stack, None, {
                    "package.json": json.dumps({"devDependencies": {"typescript": "6", "eslint": "9"}}),
                    backend_file: "",
                    "web/package.json": json.dumps({"dependencies": {"react": "19"}}),
                })
                result = detect(root, self.tree)
                self.assertEqual({a["path"]: a["stack"] for a in result["config"]["apps"]},
                                 {".": stack, "web": "react"})
                self.assertIn(".: also a typescript app in the same folder; "
                              "one stack per path, move it or add it by hand", result["notes"])


    def test_detect_does_not_scan_below_folders_without_a_package(self):
        # Catches: an O(n^2) scan of every folder for app markers when there is no package.json.
        from unittest import mock
        files = {f"d{i}/x/y/z/empty.txt": "" for i in range(30)}
        root = make_project(self.tmp, None, files)
        with mock.patch("omi_skills.setup.use_cases.detect._has_app_file") as scan:
            result = detect(root, self.tree)
        self.assertEqual(result["config"]["apps"], [])
        self.assertEqual(scan.call_count, 0)

if __name__ == "__main__":
    unittest.main()
