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


if __name__ == "__main__":
    unittest.main()
