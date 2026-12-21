"""Templates adapter: template folders, stack validation and non-overwriting copies."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import PLUGIN, SCRIPTS
from omi_skills.shared.domain.stacks import NO_SCAFFOLD, STACKS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.adapters.templates import Templates  # noqa: E402

TEMPLATES = PLUGIN / "templates"


class TemplatesAdapter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.templates = Templates()

    def tearDown(self):
        self._tmp.cleanup()

    def test_every_stack_has_a_template(self):
        self.assertEqual({p.name for p in TEMPLATES.iterdir()}, set(STACKS) - set(NO_SCAFFOLD))
        self.assertEqual({p.name for p in (TEMPLATES / "database").iterdir()}, {"postgres"})

    def test_directory_rejects_unknown_stacks_and_engines(self):
        # Catches: a wrong template folder silently scaffolded when --stack is unknown.
        with self.assertRaisesRegex(ValueError, "stack 'bogus' is not one of"):
            self.templates.directory("bogus", None)
        with self.assertRaisesRegex(ValueError, "stack 'database' needs --database postgres"):
            self.templates.directory("database", "mssql")

    def test_copy_renders_name_and_never_overwrites(self):
        # Catches: a copied skeleton overwriting a file the user already wrote.
        target = self.root / "app"
        (target / "cmd" / "api").mkdir(parents=True)
        (target / "cmd" / "api" / "main.go").write_text("// mine\n", encoding="utf-8")
        created = self.templates.copy(self.templates.directory("go", None), target, "api")
        self.assertNotIn(target / "cmd" / "api" / "main.go", created)
        self.assertEqual((target / "cmd" / "api" / "main.go").read_text(encoding="utf-8"), "// mine\n")


if __name__ == "__main__":
    unittest.main()
