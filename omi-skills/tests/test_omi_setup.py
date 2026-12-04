"""omi_setup.py: app detection and skill isolation, so setup needs no file reading by the model."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, make_project

sys.path.insert(0, str(SCRIPTS))
import omi_setup  # noqa: E402


class Detect(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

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
        result = omi_setup.detect(root)
        self.assertEqual(result["config"]["apps"], [
            {"path": "api", "stack": "go", "database": "postgres"},
            {"path": "web", "stack": "nextjs"},
        ])
        self.assertEqual(result["config"]["verify"], ["go -C api test ./...", "npm --prefix web test"])
        self.assertIn("tools: left out (package.json without react or next)", result["notes"])

    def test_detect_sqlproj(self):
        # Catches: a SQL Server database project missed, or its folders read as another stack.
        root = make_project(self.tmp, None, {
            "api/go.mod": "require github.com/microsoft/go-mssqldb v1\n",
            "api/cmd/api/main.go": "",
            "database/ShopDb/ShopDb.sqlproj": "<Project />",
            "database/ShopDb/dbo/Tables/Customers.sql": "",
            "database/ShopDb/tools/package.json": json.dumps({"dependencies": {"react": "19"}}),
        })
        result = omi_setup.detect(root)
        self.assertEqual(result["config"]["apps"], [
            {"path": "api", "stack": "go", "database": "mssql"},
            {"path": "database/ShopDb", "stack": "database", "database": "mssql"},
        ])
        self.assertFalse(any("ShopDb" in n for n in result["notes"]), result["notes"])
        self.assertIn("dotnet build database/ShopDb", result["config"]["verify"])

    def test_detect_postgres_project(self):
        root = make_project(self.tmp, None, {"database/shop_db/public/tables/x.sql": "",
                                             "database/shop_db/schema.sql": ""})
        self.assertEqual(omi_setup.detect(root)["config"]["apps"],
                         [{"path": "database/shop_db", "stack": "database", "database": "postgres"}])

    def test_nested_same_stack_is_one_app(self):
        # Catches: every csproj of a solution proposed as its own app.
        root = make_project(self.tmp, None, {
            "Shop.sln": "",
            "src/Shop.Api/Shop.Api.csproj": '<PackageReference Include="Npgsql" />',
            "src/Shop.Api/Migrations/x.cs": "",
        })
        apps = omi_setup.detect(root)["config"]["apps"]
        self.assertEqual(apps, [{"path": ".", "stack": "dotnet", "database": "postgres"}])

    def test_custom_migrations_folder_and_ambiguous_db(self):
        # Catches: migrations in a non-default folder going unchecked; a guessed database.
        root = make_project(self.tmp, None, {
            "a/go.mod": "require github.com/jackc/pgx/v5 v5\n",
            "a/db/migrations/0001.sql": "",
            "b/requirements.txt": "psycopg\npyodbc\n",
            "b/app.py": "",
        })
        result = omi_setup.detect(root)
        self.assertEqual(result["config"]["apps"][0], {"path": "a", "stack": "go", "database": "postgres",
                                                       "migrations": "db/migrations"})
        self.assertEqual(result["config"]["apps"][1], {"path": "b", "stack": "python"})
        self.assertTrue(any("both postgres and mssql" in n for n in result["notes"]))

    def test_makefile_test_wins_and_write_never_overwrites(self):
        # Catches: invented per-app commands when the project has one; clobbering an existing config.
        root = make_project(self.tmp, None, {"go.mod": "", "Makefile": "test:\n\tgo test ./...\n"})
        self.assertEqual(omi_setup.detect(root)["config"]["verify"], ["make test"])
        self.assertEqual(omi_setup.main(["detect", "--root", str(root), "--write"]), 0)
        written = json.loads((root / ".omi-skills.json").read_text(encoding="utf-8"))
        self.assertEqual(written["apps"], [{"path": ".", "stack": "go"}])
        self.assertEqual(omi_setup.main(["detect", "--root", str(root), "--write"]), 1)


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
        result = omi_setup.detect(root)
        self.assertEqual(result["config"]["apps"], [
            {"path": "my web", "stack": "react"},
            {"path": "svc", "stack": "python", "database": "postgres", "migrations": "migrations/versions"},
        ])
        self.assertEqual(result["config"]["verify"], ['npm --prefix "my web" test', "pytest svc"])

    def test_backend_and_web_in_one_folder_is_noted(self):
        # Catches: a react app silently dropped when it shares a folder with a backend.
        root = make_project(self.tmp, None, {
            "pyproject.toml": "", "package.json": json.dumps({"dependencies": {"react": "19"}})})
        result = omi_setup.detect(root)
        self.assertEqual(result["config"]["apps"], [{"path": ".", "stack": "python"}])
        self.assertTrue(any("also a react app" in n for n in result["notes"]))


class Isolation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root, self.home = base / "proj", base / "home"
        skill = "---\nname: {n}\ndescription: >\n  {d}\n---\nbody\n"
        make_project(self.home / ".claude", None, {
            "settings.json": json.dumps({"enabledPlugins": {"helper@market": True, "off@market": True,
                                                            "acct@synced": True, "lib@synced": True}}),
            "plugins/installed_plugins.json": json.dumps({"plugins": {
                "helper@market": [{"scope": "project", "projectPath": str(self.root),
                                   "installPath": str(base / "pl" / "helper")}],
                "off@market": [{"scope": "user", "installPath": str(base / "pl" / "off")}],
                "elsewhere@market": [{"scope": "project", "projectPath": str(base / "other"),
                                      "installPath": str(base / "pl" / "helper")}],
                "omi-skills@omi-framework": [{"scope": "user", "installPath": str(base / "pl" / "helper")}],
            }}),
            "skills/notes/SKILL.md": skill.format(n="notes", d="Keep a diary."),
            "plugins/synced/bucket/abc~g2/.claude-plugin/plugin.json": json.dumps({"name": "lib"}),
            "plugins/synced/bucket/abc~g2/skills/tdd2/SKILL.md": skill.format(n="tdd2", d="Red-green TDD."),
        })
        make_project(base / "pl", None, {
            "helper/skills/systematic/SKILL.md": skill.format(n="systematic", d="Find the root cause of bugs."),
            "helper/skills/drive/SKILL.md": skill.format(
                n="drive", d="Click through pages. Not for: planning, debugging or UI design."),
            "off/skills/x/SKILL.md": skill.format(n="x", d="Write a commit message."),
        })
        make_project(self.root, None, {
            ".claude/settings.json": json.dumps({"enabledPlugins": {"off@market": False}, "model": "opus"}),
            ".claude/skills/tdd/SKILL.md": skill.format(n="tdd", d="Test-driven development."),
        })

    def tearDown(self):
        self._tmp.cleanup()

    def test_lists_visible_skills_and_flags_overlaps(self):
        # Catches: listing plugins of other projects, disabled ones or omi itself; missed overlaps.
        r = omi_setup.isolation(self.root, self.home)
        self.assertEqual([(p["id"], p["jobs"]) for p in r["plugins"]],
                         [("helper@market", ["debug"]), ("acct@synced", []), ("lib@synced", ["execute"])])
        self.assertTrue(any(n.startswith("acct@synced: synced from claude.ai, not found") for n in r["notes"]))
        self.assertEqual([(s["name"], s["source"], s["jobs"]) for s in r["skills"]],
                         [("notes", "personal", []), ("tdd", "project", ["execute"])])

    def test_apply_merges_and_hides_denied(self):
        # Catches: settings keys lost on write, duplicate deny rules, denied skills listed again.
        omi_setup.apply_isolation(self.root, ["helper@market", "tdd"])
        omi_setup.apply_isolation(self.root, ["tdd"])
        data = json.loads((self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["model"], "opus")
        self.assertEqual(data["enabledPlugins"], {"off@market": False, "helper@market": False})
        self.assertEqual(data["permissions"]["deny"], ["Skill(tdd)"])
        r = omi_setup.isolation(self.root, self.home)
        self.assertEqual([p["id"] for p in r["plugins"]], ["acct@synced", "lib@synced"])
        self.assertEqual([s["name"] for s in r["skills"]], ["notes"])

    def test_apply_turns_off_in_local_settings_too(self):
        # Catches: --apply writing settings.json while settings.local.json keeps the plugin on.
        local = self.root / ".claude" / "settings.local.json"
        local.write_text(json.dumps({"enabledPlugins": {"helper@market": True}, "x": 1}), encoding="utf-8")
        omi_setup.apply_isolation(self.root, ["helper@market"])
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")),
                         {"enabledPlugins": {"helper@market": False}, "x": 1})
        self.assertNotIn("helper@market", [p["id"] for p in omi_setup.isolation(self.root, self.home)["plugins"]])

    def test_apply_refuses_what_it_cannot_round_trip(self):
        # Catches: non-UTF-8 text silently dropped from settings.json, or odd shapes overwritten.
        path = self.root / ".claude" / "settings.json"
        for raw in ('{"env": {"G": "caf\xe9"}}'.encode("cp1252"), b'{"permissions": null}', b"[1]"):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                with self.assertRaises(SystemExit):
                    omi_setup.apply_isolation(self.root, ["tdd"])
                self.assertEqual(path.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
