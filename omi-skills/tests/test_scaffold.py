"""omi_setup.py scaffold: folder skeletons per stack, copied by a script, never over existing files."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from helpers import PLUGIN, SCRIPTS, make_project, run_main

sys.path.insert(0, str(SCRIPTS))
import omi_setup  # noqa: E402
from omi_check.stacks import STACKS  # noqa: E402
from omi_setup import scaffold  # noqa: E402

TEMPLATES = PLUGIN / "templates"


class Scaffold(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_every_stack_has_a_template(self):
        self.assertEqual({p.name for p in TEMPLATES.iterdir()}, set(STACKS))
        self.assertEqual({p.name for p in (TEMPLATES / "database").iterdir()}, {"mssql", "postgres"})

    def test_scaffold_passes_omi_check(self):
        # Catches: templates drifting from what omi-check enforces.
        cases = [(s, None) for s in STACKS if s != "database"] + [("database", "mssql"), ("database", "postgres")]
        for stack, db in cases:
            with self.subTest(stack=stack, db=db):
                app = {"path": "app", "stack": stack, **({"database": db} if db else {})}
                root = make_project(self.tmp / f"{stack}-{db}", {"apps": [app]}, {"app/.keep": ""})
                created = scaffold(root, "app", stack, name="Shop Api", database=db)
                self.assertTrue(created)
                code, out = run_main(["--root", str(root)])
                self.assertEqual(code, 0, out)

    def test_scaffold_renders_name_per_stack(self):
        cases = {
            ("go", None): "app/cmd/shop-api/main.go",
            ("python", None): "app/src/shop_api/main.py",
            ("dotnet", None): "app/src/ShopApi/Program.cs",
            ("database", "mssql"): "app/ShopApi.sqlproj",
            ("database", "postgres"): "app/schema.sql",
        }
        for (stack, db), want in cases.items():
            with self.subTest(stack=stack, db=db):
                root = self.tmp / f"{stack}-{db}"
                self.assertIn(want, scaffold(root, "app", stack, name="Shop Api", database=db))
        sqlproj = (self.tmp / "database-mssql/app/ShopApi.sqlproj").read_text(encoding="utf-8")
        self.assertIn("<Name>ShopApi</Name>", sqlproj)
        self.assertNotIn("{{name}}", sqlproj)

    def test_scaffold_default_name(self):
        self.assertIn("orders-api/cmd/orders-api/main.go", scaffold(self.tmp, "orders-api", "go"))
        root = self.tmp / "ShopDb"
        root.mkdir()
        self.assertIn("ShopDb.sqlproj", scaffold(root, ".", "database", database="mssql"))

    def test_scaffold_never_overwrites(self):
        # Catches: scaffold after `go mod init` or an existing project wiping the user's files.
        root = make_project(self.tmp, None, {"app/cmd/api/main.go": "// mine\n"})
        first = scaffold(root, "app", "go", name="api")
        self.assertNotIn("app/cmd/api/main.go", first)
        self.assertEqual((root / "app/cmd/api/main.go").read_text(encoding="utf-8"), "// mine\n")
        self.assertEqual(scaffold(root, "app", "go", name="api"), [])

    def test_scaffold_nextjs_src_dir(self):
        root = make_project(self.tmp, None, {"app/src/app/page.tsx": ""})
        created = scaffold(root, "app", "nextjs")
        self.assertIn("app/src/features/.gitkeep", created)
        self.assertFalse((root / "app/features").exists())

    def test_scaffold_database_needs_engine(self):
        with self.assertRaises(ValueError):
            scaffold(self.tmp, "db", "database")

    def test_scaffold_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = omi_setup.main(["scaffold", "--root", str(self.tmp), "--app", "api", "--stack", "go"])
        self.assertEqual(code, 0)
        self.assertIn("created api/cmd/api/main.go", out.getvalue())
        self.assertIn("omi-setup: 2 created, 0 already there", out.getvalue())


if __name__ == "__main__":
    unittest.main()
