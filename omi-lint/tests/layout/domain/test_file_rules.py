import unittest

import helpers  # noqa: F401
from omi_lint.layout.domain.file_rules import path_violations
from omi_lint.shared.domain.config import App
from omi_lint.shared.domain.layer_table import LayerTable
from omi_lint.shared.domain.stacks import STACKS


class FileRules(unittest.TestCase):
    def test_go_file_outside_layout(self):
        app = App(path="api", stack="go")
        violations = path_violations(app, STACKS["go"], "handlers.go", set())
        self.assertEqual([(v.rule, v.path) for v in violations], [("layout", "api/handlers.go")])

    def test_wrong_case_name(self):
        app = App(path="api", stack="go")
        violations = path_violations(app, STACKS["go"], "internal/orders/Bad.go", set())
        self.assertEqual([(v.rule, v.path) for v in violations], [("naming", "api/internal/orders/Bad.go")])

    def test_python_entry_folder(self):
        app = App(path="api", stack="python")
        for rel in ("src/shop_api/entry/main.py", "src/shop_api/entry/config.py", "src/shop_api/entry/__init__.py"):
            self.assertEqual(path_violations(app, STACKS["python"], rel, set()), [], rel)
        old = path_violations(app, STACKS["python"], "src/shop_api/main.py", set())
        self.assertEqual(old, [])

    def test_go_declared_layer_outside_internal_is_in_the_layout(self):
        # Catches: a .go file in a declared layer beside internal/ reported as `layout`,
        # or a whole-part prefix (contractsx) accepted because it starts with the layer name.
        app = App(path="api", stack="go", layers=LayerTable({"contracts": ()}))
        self.assertEqual(path_violations(app, STACKS["go"], "contracts/events.go", set()), [])
        self.assertEqual(path_violations(app, STACKS["go"], "contracts/sub/events.go", set()), [])
        plain = App(path="api", stack="go")
        self.assertEqual([(v.rule, v.path) for v in path_violations(plain, STACKS["go"], "contracts/events.go", set())],
                         [("layout", "api/contracts/events.go")])
        self.assertEqual([(v.rule, v.path) for v in path_violations(app, STACKS["go"], "contractsx/a.go", set())],
                         [("layout", "api/contractsx/a.go")])

    def test_go_package_above_migrations_is_in_the_layout(self):
        # Catches: a Go package in the first folder of a Go app's migrations path reported as `layout`.
        app = App(path="api", stack="go", database="postgres",
                  migrations="database/scripts/migrations")
        self.assertEqual(path_violations(app, STACKS["go"], "database/embed.go", set()), [])
        self.assertEqual([(v.rule, v.path) for v in path_violations(app, STACKS["go"], "database/sub/x.go", set())],
                         [("layout", "api/database/sub/x.go")])
        self.assertEqual([(v.rule, v.path) for v in path_violations(app, STACKS["go"], "other/x.go", set())],
                         [("layout", "api/other/x.go")])
        plain = App(path="api", stack="go", migrations="database/scripts/migrations")
        self.assertEqual([(v.rule, v.path) for v in path_violations(plain, STACKS["go"], "database/embed.go", set())],
                         [("layout", "api/database/embed.go")])

    def test_nextjs_proxy_is_an_entry(self):
        app = App(path="web", stack="nextjs")
        for rel in ("proxy.ts", "src/proxy.ts", "proxy.js", "middleware.ts"):
            self.assertEqual(path_violations(app, STACKS["nextjs"], rel, set()), [], rel)

    def test_nextjs_entry_tests_are_accepted(self):
        app = App(path="web", stack="nextjs")
        for rel in ("src/proxy.test.ts", "middleware.spec.ts", "src/instrumentation.test.ts"):
            self.assertEqual(path_violations(app, STACKS["nextjs"], rel, set()), [], rel)

    def test_react_entry_tests_are_accepted(self):
        app = App(path="web", stack="react")
        for rel in ("src/App.test.tsx", "src/main.spec.ts"):
            self.assertEqual(path_violations(app, STACKS["react"], rel, set()), [], rel)

    def test_nextjs_helper_test_is_outside_layout(self):
        app = App(path="web", stack="nextjs")
        self.assertEqual([(v.rule, v.path) for v in path_violations(app, STACKS["nextjs"], "src/helper.test.ts", set())],
                         [("layout", "web/src/helper.test.ts")])

    def test_react_proxy_test_is_outside_layout(self):
        app = App(path="web", stack="react")
        self.assertEqual([(v.rule, v.path) for v in path_violations(app, STACKS["react"], "src/proxy.test.ts", set())],
                         [("layout", "web/src/proxy.test.ts")])

    def test_web_public_folder_is_free(self):
        for stack in ("react", "nextjs"):
            app = App(path="web", stack=stack)
            for rel in ("public/sw.js", "public/vendor/Some_File.js"):
                self.assertEqual(path_violations(app, STACKS[stack], rel, set()), [], (stack, rel))
            self.assertEqual(
                [(v.rule, v.path) for v in path_violations(app, STACKS[stack], "src/public/a.js", set())],
                [("layout", "web/src/public/a.js")],
                stack,
            )

    def test_typescript_allowed_paths(self):
        app = App(path="api", stack="typescript")
        for rel in ("src/features/orders/domain/order.ts", "src/shared/adapters/database.ts",
                    "src/entry/index.ts", "vitest.config.ts", "worker-configuration.d.ts",
                    "src/vite-env.d.ts"):
            self.assertEqual(path_violations(app, STACKS["typescript"], rel, set()), [], rel)

    def test_typescript_outside_layout(self):
        app = App(path="api", stack="typescript")
        fix = "move into src/features/<feature>/, src/shared/ or src/entry/"
        for rel in ("src/index.ts", "src/routes/orders.ts", "lib/x.ts"):
            self.assertEqual(
                [(v.rule, v.path, v.fix) for v in path_violations(app, STACKS["typescript"], rel, set())],
                [("layout", f"api/{rel}", fix)], rel)

    def test_typescript_folder_naming(self):
        app = App(path="api", stack="typescript")
        self.assertEqual(
            [(v.rule, v.path, v.fix) for v in path_violations(app, STACKS["typescript"],
                                                              "src/features/Orders/domain/order.ts", set())],
            [("naming", "api/src/features/Orders", "rename to orders")])

    def test_typescript_file_naming(self):
        app = App(path="api", stack="typescript")
        self.assertEqual(
            [(v.rule, v.path, v.fix) for v in path_violations(app, STACKS["typescript"],
                                                              "src/features/orders/domain/Order.ts", set())],
            [("naming", "api/src/features/orders/domain/Order.ts", "rename to order.ts")])

    def test_typescript_tests_are_free(self):
        app = App(path="api", stack="typescript")
        self.assertEqual(path_violations(app, STACKS["typescript"], "tests/helpers/db.ts", set()), [])


if __name__ == "__main__":
    unittest.main()
