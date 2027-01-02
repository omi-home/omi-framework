"""scaffold use case: folder skeletons per stack, copied by a port, never over existing files."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, SCRIPTS, make_project, run_main

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.templates import Templates  # noqa: E402
from omi_skills.setup.use_cases.scaffold import scaffold  # noqa: E402
from omi_skills.shared.domain.stacks import NO_SCAFFOLD, STACKS  # noqa: E402

TEMPLATES = PLUGIN / "templates"


class Scaffold(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.templates = Templates()

    def tearDown(self):
        self._tmp.cleanup()

    def test_scaffold_passes_the_checker(self):
        # Catches: templates drifting from what omi-check enforces.
        cases = [(s, None) for s in STACKS if s not in ("database", *NO_SCAFFOLD)] + [("database", "postgres")]
        for stack, db in cases:
            with self.subTest(stack=stack, db=db):
                app = {"path": "app", "stack": stack, **({"database": db} if db else {})}
                root = make_project(self.tmp / f"{stack}-{db}", {"apps": [app]}, {"app/.keep": ""})
                created = scaffold(root, "app", stack, self.templates, name="Shop Api", database=db)
                self.assertTrue(created)
                code, out = run_main(["--root", str(root)])
                self.assertEqual(code, 0, out)

    def test_scaffold_renders_name_per_stack(self):
        cases = {
            ("go", None): "app/cmd/shop-api/main.go",
            ("python", None): "app/src/shop_api/entry/main.py",
            ("dotnet", None): "app/src/ShopApi/Program.cs",
            ("database", "postgres"): "app/public/tables/.gitkeep",
        }
        for (stack, db), want in cases.items():
            with self.subTest(stack=stack, db=db):
                root = self.tmp / f"{stack}-{db}"
                self.assertIn(want, scaffold(root, "app", stack, self.templates, name="Shop Api", database=db))

    def test_scaffold_default_name(self):
        self.assertIn("orders-api/cmd/orders-api/main.go", scaffold(self.tmp, "orders-api", "go", self.templates))
        self.assertIn("Shop/src/shop/entry/main.py", scaffold(self.tmp, "Shop", "python", self.templates))

    def test_scaffold_never_overwrites(self):
        # Catches: scaffold after `go mod init` or an existing project wiping the user's files.
        root = make_project(self.tmp, None, {"app/cmd/api/main.go": "// mine\n"})
        first = scaffold(root, "app", "go", self.templates, name="api")
        self.assertNotIn("app/cmd/api/main.go", first)
        self.assertEqual((root / "app/cmd/api/main.go").read_text(encoding="utf-8"), "// mine\n")
        self.assertEqual(scaffold(root, "app", "go", self.templates, name="api"), [])

    def test_scaffold_typescript(self):
        # Catches: a TypeScript API scaffold missing its entry point, feature or shared folder.
        config = {"apps": [{"path": "app", "stack": "typescript"}]}
        root = make_project(self.tmp, config, {"app/.keep": ""})
        created = scaffold(root, "app", "typescript", self.templates, name="Shop Api")
        self.assertEqual(sorted(created), ["app/src/entry/index.ts", "app/src/features/.gitkeep",
                                           "app/src/shared/.gitkeep"])
        self.assertEqual((root / "app/src/entry/index.ts").read_text(encoding="utf-8"),
                         "// Entry point: read the settings, wire adapters into use cases, register the routes.\n"
                         "export {};\n")
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)

    def test_scaffold_nextjs_src_dir(self):
        root = make_project(self.tmp, None, {"app/src/app/page.tsx": ""})
        created = scaffold(root, "app", "nextjs", self.templates)
        self.assertIn("app/src/features/.gitkeep", created)
        self.assertFalse((root / "app/features").exists())

    def test_scaffold_go_ignores_nextjs_src_dir(self):
        # Catches: any stack with src/app/ taking the nextjs target and writing under src/ twice.
        root = make_project(self.tmp, None, {"app/src/app/page.tsx": ""})
        created = scaffold(root, "app", "go", self.templates, name="api")
        self.assertEqual([p for p in created if p.startswith("app/src/")], [])
        self.assertIn("app/cmd/api/main.go", created)
        self.assertFalse((root / "app/src/cmd").exists())

    def test_scaffold_refuses_an_app_with_layers_before_writing(self):
        # Catches: the feature-layout skeleton copied into an app that declares its own layers,
        # including a broken empty/null table that only a presence check refuses.
        for layers in ({"internal/domain": []}, {}, None):
            with self.subTest(layers=layers):
                settings = {"skills": {"apps": [{"path": "app", "stack": "go", "layers": layers}]}}
                with self.assertRaisesRegex(
                        ValueError, r"^app 'app' declares its own layers; the template is for the feature layout$"):
                    scaffold(self.tmp / "app", "app", "go", self.templates, settings=settings)
                self.assertFalse((self.tmp / "app/app").exists())

    def test_scaffold_database_needs_engine(self):
        for db in (None, "mssql"):
            with self.subTest(db=db), self.assertRaises(ValueError):
                scaffold(self.tmp, "db", "database", self.templates, database=db)


if __name__ == "__main__":
    unittest.main()
