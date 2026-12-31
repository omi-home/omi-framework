"""go_layers: placing files and imports by a declared layer table."""
import unittest

import helpers  # noqa: F401
from omi_lint.architecture.domain.go_layers import flat_fix, layer_of, problem
from omi_lint.shared.domain.layer_table import LayerTable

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

    def test_self_import_never_listed_in_the_may_wording(self):
        # Catches: a table listing the source itself making the refusal fix name the source as importable.
        table = LayerTable({
            "internal/domain": (),
            "internal/app": ("internal/app", "internal/domain"),
            "internal/store": (),
        }, ())
        found = problem(table, "internal/app", "example.com/x/internal/store", "internal/store")
        self.assertIsNotNone(found)
        self.assertEqual(found[1], "internal/app may import internal/domain")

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

    def test_unlisted_internal_import_is_refused(self):
        # Catches: flat never sees an imported generated file, so an unlisted internal/ import slipped past.
        found = problem(TABLE, "internal/domain", "example.com/x/internal/db", "internal/db")
        self.assertIsNotNone(found)
        text, fix = found
        self.assertEqual(text, "internal/domain imports example.com/x/internal/db, which is in no declared layer")
        self.assertIn("no other layer", fix)
        self.assertIn("layers", fix)
        found = problem(TABLE, "internal/store", "example.com/x/internal/db", "internal/db")
        self.assertIsNotNone(found)
        text, fix = found
        self.assertEqual(text, "internal/store imports example.com/x/internal/db, which is in no declared layer")
        self.assertIn("internal/app", fix)
        self.assertIn("internal/domain", fix)
        self.assertIn("layers", fix)

    def test_unlisted_cmd_is_refused(self):
        # Catches: cmd/ imports from a layer other than the move-out hint naming the allowed layers.
        found = problem(TABLE, "internal/domain", "example.com/x/cmd/api", "cmd/api")
        self.assertIsNotNone(found)
        self.assertEqual(found[1], "move the shared code out of cmd/: internal/domain may import no other layer")

    def test_declared_layer_outside_internal_is_judged_by_the_table(self):
        # Catches: a declared layer beside internal/ (contracts/) skipped by the import table.
        allowed = LayerTable({"internal/app": ("contracts",), "contracts": ()}, ())
        self.assertIsNone(problem(allowed, "internal/app", "example.com/x/contracts", "contracts"))
        refused = LayerTable({"internal/domain": (), "contracts": ()}, ())
        self.assertEqual(
            problem(refused, "internal/domain", "example.com/x/contracts", "contracts"),
            ("internal/domain imports contracts (example.com/x/contracts)",
             "internal/domain may import no other layer"))
        outside = LayerTable({"contracts": (), "internal/domain": ()}, ())
        self.assertEqual(
            problem(outside, "contracts", "example.com/x/internal/domain", "internal/domain"),
            ("contracts imports internal/domain (example.com/x/internal/domain)",
             "contracts may import no other layer"))

    def test_undeclared_folder_outside_internal_is_allowed(self):
        # Catches: an undeclared folder beside internal/ (tools/) refused like an unlisted internal/ one.
        table = LayerTable({"internal/domain": ()}, ())
        self.assertIsNone(problem(table, "internal/domain", "example.com/x/tools", "tools"))

    def test_pkg_import_is_no_finding(self):
        # Catches: a folder outside internal/ and cmd/ (pkg/) refused as if it were an unlisted layer.
        self.assertIsNone(problem(TABLE, "internal/domain", "example.com/x/pkg/db", "pkg/db"))
        self.assertIsNone(problem(TABLE, "internal/domain", "example.com/x/pkg", "pkg"))

    def test_source_in_no_layer_is_no_finding(self):
        self.assertIsNone(problem(TABLE, "internal/helpers", "example.com/x/internal/domain", "internal/domain"))
        self.assertIsNone(problem(TABLE, "internal/helpers", "example.com/x/internal/db", "internal/db"))


if __name__ == "__main__":
    unittest.main()
