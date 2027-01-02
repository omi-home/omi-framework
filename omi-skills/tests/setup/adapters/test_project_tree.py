"""ProjectTree adapter: walks a project without entering dependency or hidden folders."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.project_tree import ProjectTree  # noqa: E402


class ProjectTreeAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.tree = ProjectTree()

    def tearDown(self):
        self._tmp.cleanup()

    def test_has_features_ignores_placeholders_and_platform(self):
        # Catches: a scaffold with only .gitkeep or platform/ counted as a project with features.
        for rel in ("internal/platform/db.go", "internal/orders/.gitkeep"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        self.assertFalse(self.tree.has_features(self.root, "go"))
        (self.root / "internal/orders/service.go").write_text("", encoding="utf-8")
        self.assertTrue(self.tree.has_features(self.root, "go"))

    def test_has_features_per_stack_pattern(self):
        # Catches: a stack's feature glob that matches nothing, or a __pycache__ file counted as a feature.
        cases = [("python", "src/app/features/orders/service.py"), ("react", "src/features/orders/index.ts"),
                 ("nextjs", "features/orders/index.ts"), ("nextjs", "src/features/orders/index.ts"),
                 ("typescript", "src/features/orders/domain/order.ts"),
                 ("dotnet", "Features/Orders/OrderService.cs"), ("dotnet", "src/Shop/Features/Orders/O.cs")]
        for stack, rel in cases:
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                self.assertFalse(self.tree.has_features(root, stack))
                (root / rel).parent.mkdir(parents=True)
                (root / rel).write_text("", encoding="utf-8")
                self.assertTrue(self.tree.has_features(root, stack), rel)
        with tempfile.TemporaryDirectory() as t:
            for rel in ("src/app/features/orders/__init__.py", "src/app/features/orders/__pycache__/x.pyc"):
                (Path(t) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(t) / rel).write_text("", encoding="utf-8")
            self.assertFalse(self.tree.has_features(Path(t), "python"))

    def test_walk_dirs_prunes_ignored_and_hidden_folders(self):
        # Catches: node_modules or .git folders proposed as apps by detect.
        for rel in ("app/node_modules/x.go", "app/.git/config", "app/src/a.go"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        rels = [rel for rel, _, files in self.tree.walk_dirs(self.root)]
        self.assertEqual(rels, [".", "app", "app/src"])

    def test_migrations_keeps_the_deepest_versions_folder(self):
        # Catches: both migrations and migrations/versions proposed as two separate folders.
        path = self.root / "svc" / "migrations" / "versions" / "001.sql"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        self.assertEqual(self.tree.migrations(self.root / "svc", "python"), ("migrations/versions", ""))


if __name__ == "__main__":
    unittest.main()
