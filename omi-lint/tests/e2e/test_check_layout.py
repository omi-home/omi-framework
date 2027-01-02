"""omi-check rules 1-2 (layout, naming), config loading and CLI behaviour."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from helpers import make_project, run_main

GO = {"path": "api", "stack": "go"}


def check(root):
    from omi_lint.entry import check_cli as cli
    return cli.run_check(Path(root)).all


class LayoutRules(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_plugin_stack_has_no_layout_rule(self):
        # Catches: a plugin repo's scripts/ and tests/ folders flagged as layout violations.
        root = make_project(self.tmp, {"apps": [{"path": "fw", "stack": "plugin"}]}, {
            "fw/omi-board/scripts/omi_board/web_data.py": "",
            "fw/omi-board/tests/test_web.py": "",
        })
        self.assertEqual(check(root), [])

    def test_plugin_stack_keeps_python_names(self):
        # Catches: the plugin stack dropping the Python file-name rule along with layout.
        root = make_project(self.tmp, {"apps": [{"path": "fw", "stack": "plugin"}]}, {
            "fw/omi-board/scripts/webData.py": "",
        })
        self.assertEqual([(v.rule, v.path) for v in check(root)],
                         [("naming", "fw/omi-board/scripts/webData.py")])

    def test_plugin_stack_allows_kebab_entry_script(self):
        # Catches: entry scripts run by path (scripts/omi-check.py) flagged as bad Python names.
        root = make_project(self.tmp, {"apps": [{"path": "fw", "stack": "plugin"}]}, {
            "fw/omi-skills/scripts/omi-check.py": "",
            "fw/omi-skills/scripts/webData.py": "",
        })
        self.assertEqual([(v.rule, v.path) for v in check(root)],
                         [("naming", "fw/omi-skills/scripts/webData.py")])

    def test_go_layout(self):
        # Catches: a Go file at the app root slipping through the feature layout.
        root = make_project(self.tmp, {"apps": [GO]}, {
            "api/cmd/server/main.go": "package main",
            "api/internal/orders/order_service.go": "package orders",
            "api/internal/platform/db.go": "package platform",
            "api/handlers.go": "package main",
        })
        vs = check(root)
        self.assertEqual([(v.rule, v.path) for v in vs], [("layout", "api/handlers.go")])
        self.assertIn("internal/<feature>/", vs[0].fix)

    def test_go_sqlc_output_names(self):
        # Catches: sqlc's generated `<queries>.sql.go` flagged as a bad name, while the
        # backend skill recommends sqlc; a real dotted name stays flagged.
        root = make_project(self.tmp, {"apps": [GO]}, {
            "api/internal/orders/db/queries.sql.go": "package db",
            "api/internal/orders/db/order_items.sql.go": "package db",
            "api/internal/orders/order.service.go": "package orders",
        })
        self.assertEqual([(v.rule, v.path) for v in check(root)],
                         [("naming", "api/internal/orders/order.service.go")])

    def test_naming_per_stack(self):
        # Catches: wrong casing for each ecosystem going unreported (or good names flagged).
        root = make_project(self.tmp, {"apps": [
            GO,
            {"path": "svc", "stack": "python"},
            {"path": "be", "stack": "dotnet"},
            {"path": "web", "stack": "nextjs"},
        ]}, {
            "api/internal/orders/OrderService.go": "",
            "svc/src/shop/features/orders/OrderRepo.py": "",
            "svc/src/shop/features/orders/order_repo.py": "",
            "be/src/Shop/Features/Orders/order_service.cs": "",
            "be/src/Shop/Features/Orders/OrderService.cs": "",
            "web/features/cart/cart-button.tsx": "",
            "web/features/cart/CartButton.tsx": "",
            "web/features/cart/useCart.ts": "",
            "web/features/cart/cart-utils.ts": "",
        })
        got = sorted((v.rule, v.path) for v in check(root))
        self.assertEqual(got, [
            ("naming", "api/internal/orders/OrderService.go"),
            ("naming", "be/src/Shop/Features/Orders/order_service.cs"),
            ("naming", "svc/src/shop/features/orders/OrderRepo.py"),
            ("naming", "web/features/cart/cart-button.tsx"),
        ])

    def test_tool_generated_files(self):
        # Catches: files that shadcn, Alembic and pytest require flagged on every fresh project.
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"},
                                                {"path": "spa", "stack": "react"},
                                                {"path": "svc", "stack": "python", "database": "postgres"}]}, {
            "spa/src/main.tsx": "",
            "spa/src/components/ui/button.tsx": "",
            "web/components/ui/dropdown-menu.tsx": "",
            "web/src/components/ui/button.tsx": "",
            "web/features/cart/cart-button.tsx": "",
            "svc/alembic/env.py": "",
            "svc/conftest.py": "",
            "svc/src/shop/features/orders/api.py": "",
        })
        self.assertEqual([(v.rule, v.path) for v in check(root)],
                         [("naming", "web/features/cart/cart-button.tsx")])

    def test_next_app_routes_only(self):
        # Catches: components dumped into app/ (or route segments flagged as bad names).
        root = make_project(self.tmp, {"apps": [{"path": "web", "stack": "nextjs"}]}, {
            "web/app/(shop)/products/[id]/page.tsx": "",
            "web/app/layout.tsx": "",
            "web/app/products/ProductCard.tsx": "",
        })
        vs = check(root)
        self.assertEqual([(v.rule, v.path) for v in vs],
                         [("layout", "web/app/products/ProductCard.tsx")])
        self.assertEqual(vs[0].problem, "app/ holds routes and layouts only")

    def test_ignored_dirs_and_speed(self):
        # Catches: dependency folders scanned (false reports, slow Stop hook).
        files = {f"api/internal/f{i % 20}/file_{i}.go": "" for i in range(2000)}
        files.update({f"api/vendor/x/Bad{i}.go": "" for i in range(1000)})
        files.update({f"web/node_modules/pkg/Bad{i}.ts": "" for i in range(1000)})
        files["web/legacy/Old.tsx"] = ""
        root = make_project(self.tmp, {
            "apps": [GO, {"path": "web", "stack": "nextjs"}],
            "ignore": ["web/legacy/**"],
        }, files)
        start = time.perf_counter()
        vs = check(root)
        elapsed = time.perf_counter() - start
        self.assertEqual(vs, [])
        self.assertLess(elapsed, 1.0)

    def test_app_at_project_root(self):
        # Catches: single-app repos (app == root) unusable or reported with "./" paths.
        root = make_project(self.tmp, {"apps": [{"path": ".", "stack": "nextjs"}, {"path": "tools", "stack": "react"}],
                                       "ignore": ["legacy/**"]}, {
            "tools/src/main.tsx": "",
            "app/page.tsx": "",
            "features/cart/CartButton.tsx": "",
            "app/Card.tsx": "",
            "legacy/Old.tsx": "",
        })
        self.assertEqual([(v.rule, v.path) for v in check(root)], [("layout", "app/Card.tsx")])

    def test_nested_app_not_checked_by_parent(self):
        # Catches: a nested app (backend/worker) walked again with its parent's (backend's) rules.
        root = make_project(self.tmp, {"apps": [{"path": "backend", "stack": "python"},
                                                {"path": "backend/worker", "stack": "python"}]}, {
            "backend/src/shop/features/orders/api.py": "",
            "backend/worker/src/jobs/features/email/send.py": "",
        })
        self.assertEqual(check(root), [])

    def test_config_errors(self):
        # Catches: a broken config crashing or being silently ignored.
        from omi_lint.shared.domain.config import ConfigError
        from omi_lint.shared.adapters.settings_file import load_config
        cases = [
            ("{not json", "json"),
            ({"apps": [{"path": "api", "stack": "rust"}]}, "stack"),
            ({"apps": [{"path": "missing", "stack": "go"}]}, "path"),
            ({"apps": [{"stack": "go"}]}, "required"),
            ({"apps": [{"path": "api", "stack": "go", "database": "mysql"}]}, "database"),
        ]
        for raw, field in cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as t:
                root = make_project(t, raw, {"api/cmd/a/main.go": ""})
                with self.assertRaises(ConfigError) as cm:
                    load_config(root)
                self.assertIn(field, str(cm.exception).lower())
                code, _ = run_main(["--root", str(root)])
                self.assertEqual(code, 2)
        with tempfile.TemporaryDirectory() as t:
            code, out = run_main(["--root", t])
            self.assertEqual(code, 0)
            self.assertIn("nothing to check", out)

    def test_run_check_passes_file_source_scope_to_cli(self):
        # Catches (F-78): run_check wiring the real files through cli instead of a FileSource.
        from omi_lint.entry import check_cli as cli
        root = make_project(self.tmp, {"apps": [{"path": "fw", "stack": "plugin"}],
                                      "architecture": True}, {
            "fw/scripts/pkg/__init__.py": "",
            "fw/scripts/pkg/pipeline.py": "",
        })
        vs = cli.run_check(Path(root))
        arch = [v for v in vs.all if v.rule == "flat"]
        self.assertEqual([(v.rule, v.path) for v in arch],
                         [("flat", "fw/scripts/pkg/pipeline.py")])

    def test_typescript_check(self):
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "typescript"}]}, {
            "api/src/features/orders/domain/order.ts": "",
            "api/src/shared/adapters/database.ts": "",
            "api/src/entry/index.ts": "",
            "api/vitest.config.ts": "",
            "api/worker-configuration.d.ts": "",
            "api/tests/helpers/db.ts": "",
            "api/src/index.ts": "",
            "api/src/features/Orders/domain/order.ts": "",
            "api/src/features/orders/domain/Order.ts": "",
        })
        got = sorted((v.rule, v.path, v.fix) for v in check(root))
        self.assertEqual(got, [
            ("layout", "api/src/index.ts", "move into src/features/<feature>/, src/shared/ or src/entry/"),
            ("naming", "api/src/features/Orders", "rename to orders"),
            ("naming", "api/src/features/orders/domain/Order.ts", "rename to order.ts"),
        ])

    def test_cli_output_and_exit(self):
        # Catches: wrong exit codes (Stop hook/CI rely on them) or unparseable output.
        files = {"api/handlers.go": ""}
        root = make_project(self.tmp, {"apps": [GO]}, files)
        code, out = run_main(["--root", str(root)])
        lines = out.strip().splitlines()
        self.assertEqual(code, 1)
        self.assertRegex(lines[0], r"^api/handlers\.go: \[layout\] .+ → .+$")
        self.assertEqual(lines[-1], "omi-check: 1 new violation(s) (0 in baseline)")
        self.assertEqual(run_main(["--root", str(root), "--warn"])[0], 0)
        code, out = run_main(["--root", str(root), "--json"])
        self.assertEqual(len(json.loads(out)["new"]), 1)
        with tempfile.TemporaryDirectory() as t:
            warn = make_project(t, {"apps": [GO], "mode": "warn"}, files)
            self.assertEqual(run_main(["--root", str(warn)])[0], 0)


if __name__ == "__main__":
    unittest.main()
