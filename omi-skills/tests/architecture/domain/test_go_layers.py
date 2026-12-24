"""go_layers: placing files and imports by a declared layer table."""
import unittest

import helpers  # noqa: F401
from omi_skills.architecture.domain.go_layers import flat_fix, layer_of, problem
from omi_skills.shared.domain.layer_table import LayerTable

TABLE = LayerTable({
    "internal/domain": (),
    "internal/app": ("internal/domain",),
    "internal/store": ("internal/app", "internal/domain"),
    "internal/api": ("internal/app", "internal/domain"),
}, ("internal/domain", "internal/app"))

NESTED = LayerTable({
    "internal/store": ("internal/domain",),
    "internal/store/db": ("internal/domain",),
    "internal/domain": (),
}, ())


class LayerOf(unittest.TestCase):
    def test_longest_folder_wins(self):
        # Catches: a shallow layer swallowing a nested layer's files.
        self.assertEqual(layer_of(NESTED, "internal/store/db/pool.go"), "internal/store/db")
        self.assertEqual(layer_of(NESTED, "internal/store/db"), "internal/store/db")
        self.assertEqual(layer_of(NESTED, "internal/store/repo.go"), "internal/store")

    def test_whole_path_parts(self):
        # Catches: internal/app matching internal/application by string prefix.
        self.assertIsNone(layer_of(TABLE, "internal/application/x.go"))
        self.assertEqual(layer_of(TABLE, "internal/app/x.go"), "internal/app")
        self.assertIsNone(layer_of(TABLE, "internal/app2/x.go"))
        self.assertIsNone(layer_of(TABLE, "internal/doman/x.go"))

    def test_outside_listed_folders(self):
        for rel in ("cmd/api/main.go", "pkg/x.go", "internal/helpers/x.go", "main.go", ""):
            with self.subTest(rel=rel):
                self.assertIsNone(layer_of(TABLE, rel))


class FlatFix(unittest.TestCase):
    def test_unlisted_go_file_names_the_listed_ones(self):
        fix = flat_fix(TABLE, "internal/helpers/x.go")
        self.assertIsNotNone(fix)
        for layer in TABLE.imports:
            self.assertIn(layer, fix)

    def test_listed_and_exempt_give_none(self):
        for rel in ("internal/domain/order.go", "cmd/api/main.go", "pkg/x.go",
                    "internal/helpers/e2e/x.go", "internal/helpers/e2e/x_test.go",
                    "internal/helpers/README.md", "main.go"):
            with self.subTest(rel=rel):
                self.assertIsNone(flat_fix(TABLE, rel))


class Problem(unittest.TestCase):
    def test_allowed_imports(self):
        # Catches: an import the table lists refused.
        self.assertIsNone(problem(TABLE, "internal/app", "example.com/x/internal/domain", "internal/domain"))
        self.assertIsNone(problem(TABLE, "internal/store", "example.com/x/internal/app/sub", "internal/app/sub"))
        self.assertIsNone(problem(TABLE, "internal/domain", "example.com/x/internal/domain", "internal/domain"))
        self.assertIsNone(problem(TABLE, "internal/domain", "fmt", None))
        self.assertIsNone(problem(TABLE, "internal/domain", "net/mail", None))
        self.assertIsNone(problem(TABLE, "internal/store", "os", None))

    def test_refused_import_names_both_layers_and_the_fix_the_allowed_ones(self):
        found = problem(TABLE, "internal/domain", "example.com/x/internal/store", "internal/store")
        self.assertIsNotNone(found)
        text, fix = found
        self.assertIn("internal/domain", text)
        self.assertIn("internal/store", text)
        self.assertIn("internal/domain", fix)

    def test_layer_importing_itself_is_allowed(self):
        self.assertIsNone(problem(TABLE, "internal/domain", "example.com/x/internal/domain/sub", "internal/domain/sub"))

    def test_cmd_import_refused_for_a_layer(self):
        found = problem(TABLE, "internal/app", "example.com/x/cmd/api", "cmd/api")
        self.assertIsNotNone(found)
        self.assertIn("internal/app", found[0])
        self.assertIn("cmd", found[0])

    def test_pure_layer_io_refused(self):
        for package in ("os", "os/exec", "net", "net/http", "database/sql"):
            with self.subTest(package=package):
                found = problem(TABLE, "internal/domain", package, None)
                self.assertIsNotNone(found)
                self.assertIn("internal/domain", found[0])
                self.assertIn(package, found[0])

    def test_non_pure_layer_io_allowed(self):
        self.assertIsNone(problem(TABLE, "internal/store", "os", None))

    def test_folder_in_no_layer_is_no_finding(self):
        # flat reports the files there; the import rule stays out of it.
        self.assertIsNone(problem(TABLE, "internal/domain", "example.com/x/internal/helpers", "internal/helpers"))
        self.assertIsNone(problem(TABLE, "internal/helpers", "example.com/x/internal/domain", "internal/domain"))


if __name__ == "__main__":
    unittest.main()
