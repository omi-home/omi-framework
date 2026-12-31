"""migrations_home: the first folder of a Go app's migrations path (pure)."""
import unittest

import helpers  # noqa: F401
from omi_lint.shared.domain.config import App
from omi_lint.shared.domain.migrations_home import in_migrations_home, migrations_home


class MigrationsHome(unittest.TestCase):
    def test_migrations_home(self):
        # Catches: a Go package in the folder above its migrations refused as flat/layout/mirror.
        rows = [
            ("postgres", "database/scripts/migrations", "database"),
            ("postgres", "migrations", None),
            ("postgres", "internal/store/migrations", None),
            ("postgres", "cmd/x/migrations", None),
            ("postgres", "*/migrations", None),
            (None, "database/scripts/migrations", None),
        ]
        for database, migrations, want in rows:
            with self.subTest(database=database, migrations=migrations):
                self.assertEqual(migrations_home(App("api", "go", database, migrations)), want)

    def test_non_go_app_has_no_migrations_home(self):
        app = App("api", "python", "postgres", "database/scripts/migrations")
        self.assertIsNone(migrations_home(app))
        self.assertFalse(in_migrations_home(app, "database/embed.go"))

    def test_in_migrations_home(self):
        app = App("api", "go", "postgres", "database/scripts/migrations")
        for rel in ("database/embed.go", "database/database_test.go"):
            self.assertTrue(in_migrations_home(app, rel), rel)
        for rel in ("database/sub/x.go", "other/x.go", "database/notes.md", "database.go"):
            self.assertFalse(in_migrations_home(app, rel), rel)
