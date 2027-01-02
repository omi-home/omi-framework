import unittest

import helpers  # noqa: F401

from omi_lint.architecture.domain.plan_paths import path_finding
from omi_lint.shared.domain.layer_table import LayerTable

TABLE = LayerTable({
    "internal/domain": (),
    "internal/app": ("internal/domain",),
    "internal/store": ("internal/app", "internal/domain"),
}, ("internal/domain",))

NONE = lambda p: False  # noqa: E731


class PathFinding(unittest.TestCase):
    def test_go_flat_file_refused(self):
        problem, fix = path_finding("go", "internal/orders/service.go", NONE)
        self.assertTrue(problem.endswith(": flat"))
        self.assertIn("orders/", fix)

    def test_go_layered_source_accepted(self):
        self.assertIsNone(path_finding("go", "internal/orders/usecase/create_order.go",
                                       lambda p: p.endswith("create_order_test.go")))

    def test_go_module_without_its_test(self):
        problem, fix = path_finding("go", "internal/orders/usecase/a.go", NONE, "app/")
        self.assertEqual(problem, "module without its mirrored test (expected app/internal/orders/usecase/a_test.go): mirror")
        self.assertIn("(no test: <reason>)", fix)
        self.assertIsNone(path_finding("go", "internal/orders/usecase/a.go", NONE, no_test=True))
        self.assertIsNone(path_finding("go", "internal/orders/usecase/ports.go", NONE))

    def test_go_test_needs_source(self):
        rel = "internal/orders/usecase/create_order_test.go"
        problem, _ = path_finding("go", rel, NONE)
        self.assertTrue(problem.endswith(": mirror"))
        self.assertIsNone(path_finding("go", rel, lambda p: p == "internal/orders/usecase/create_order.go"))

    def test_go_internal_test_accepts_either_source(self):
        rel = "internal/a/domain/x_internal_test.go"
        self.assertIsNone(path_finding("go", rel, lambda p: p == "internal/a/domain/x.go"))
        self.assertIsNone(path_finding("go", rel, lambda p: p == "internal/a/domain/x_internal.go"))

    def test_go_internal_test_without_sources(self):
        problem, _ = path_finding("go", "internal/a/domain/x_internal_test.go", NONE, "app/")
        self.assertEqual(
            problem,
            "test does not mirror an existing file (expected "
            "app/internal/a/domain/x_internal.go or app/internal/a/domain/x.go): mirror",
        )

    def test_web_flat_refused_for_react_and_next(self):
        for stack in ("react", "nextjs"):
            problem, _ = path_finding(stack, "src/features/orders/OrderList.tsx", NONE)
            self.assertTrue(problem.endswith(": flat"))

    def test_web_test_needs_a_source(self):
        rel = "src/features/orders/components/OrderList.test.tsx"
        problem, _ = path_finding("react", rel, NONE)
        self.assertTrue(problem.endswith(": mirror"))
        self.assertIsNone(path_finding("react", rel, lambda p: p.endswith("OrderList.tsx")))

    def test_typescript_flat_refused(self):
        problem, fix = path_finding("typescript", "src/features/orders/routes.ts", NONE)
        self.assertTrue(problem.endswith(": flat"))
        self.assertEqual(fix, "move into orders/{domain,use-cases,adapters}/ or ports.ts")
        for rel in ("src/features/orders/ports.ts", "src/features/orders/adapters/db.ts", "src/entry/index.ts"):
            self.assertIsNone(path_finding("typescript", rel, NONE), rel)

    def test_typescript_test_needs_a_source(self):
        rel = "src/features/orders/domain/order.test.ts"
        problem, _ = path_finding("typescript", rel, NONE)
        self.assertTrue(problem.endswith(": mirror"))
        self.assertIsNone(path_finding("typescript", rel, lambda p: p == "src/features/orders/domain/order.ts"))

    def test_go_declared_layers(self):
        # Catches: a created file placed by the feature folders instead of the app's table.
        self.assertIsNone(path_finding("go", "internal/domain/a.go",
                                       lambda p: p.endswith("a_test.go"), layers=TABLE))
        problem, fix = path_finding("go", "internal/helpers/a.go", NONE, layers=TABLE)
        self.assertTrue(problem.endswith(": flat"))
        self.assertIn("internal/domain", fix)
        problem, fix = path_finding("go", "internal/domain/a.go", NONE, "app/", layers=TABLE)
        self.assertEqual(problem, "module without its mirrored test (expected app/internal/domain/a_test.go): mirror")
        self.assertIsNone(path_finding("go", "internal/domain/a.go", NONE, no_test=True, layers=TABLE))
        self.assertIsNone(path_finding("go", "cmd/api/main.go", NONE, layers=TABLE))

    def test_go_source_accepts_an_internal_test(self):
        # Catches: a created source whose only mirrored test is `<name>_internal_test.go` being refused.
        rel = "internal/orders/usecase/a.go"
        internal_test = "internal/orders/usecase/a_internal_test.go"
        self.assertIsNone(path_finding("go", rel, lambda p: p == internal_test))
        self.assertIsNone(path_finding("go", "internal/domain/a.go",
                                      lambda p: p == "internal/domain/a_internal_test.go", layers=TABLE))
        problem, fix = path_finding("go", rel, NONE, "app/")
        self.assertEqual(problem,
                         "module without its mirrored test (expected app/internal/orders/usecase/a_test.go): mirror")
        self.assertIn("- Create: app/internal/orders/usecase/a_test.go", fix)

    def test_web_public_files_have_no_finding(self):
        # Catches: a planned file under public/ refused by the mirror rule, though the web checks skip it.
        for stack in ("react", "nextjs"):
            with self.subTest(stack=stack):
                self.assertIsNone(path_finding(stack, "public/a.test.js", NONE))
        problem, _ = path_finding("typescript", "public/a.test.js", NONE)
        self.assertTrue(problem.endswith(": mirror"))

    def test_other_stack_ignored(self):
        self.assertIsNone(path_finding("python", "x.py", NONE))
