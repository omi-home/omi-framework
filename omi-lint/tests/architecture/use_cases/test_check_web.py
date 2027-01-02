"""check_web: flat/layers/mirror/sections over in-memory React, Next.js and TypeScript API projects."""
import tempfile
import unittest

import helpers  # noqa: F401
from fake_file_source import FakeFileSource
from helpers import make_project

from omi_lint.architecture.adapters.web_imports import WebImports
from omi_lint.architecture.use_cases.check_web import check_web
from omi_lint.shared.adapters.settings_file import load_config

F = "src/features/orders/"


def react():
    return {
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
        "src/main.tsx": 'import App from "./App";\n',
        "src/App.tsx": 'import { OrderList } from "@/features/orders/components/OrderList";\n',
        F + "model/order.ts": "export type Order = { id: string };\n",
        F + "model/order.test.ts": "",
        F + "api/orders-api.ts": 'export const getOrders = () => fetch("/orders");\n',
        F + "use-cases/list-orders.ts":
            'import { getOrders } from "../api/orders-api";\nimport type { Order } from "../model/order";\n',
        F + "use-cases/useOrders.ts": 'import { useState } from "react";\n',
        F + "components/OrderList.tsx":
            'import { listOrders } from "../use-cases/list-orders";\nimport { Button } from "@/components/ui/button";\n',
        F + "components/OrderList.test.tsx": "",
        F + "components/OrderList.stories.tsx": 'import { getOrders } from "../api/orders-api";\n',
        "src/components/ui/button.tsx": 'export const Button = () => fetch("/x");\n',
        "src/shared/model/utils.ts": "export const cn = () => '';\n",
    }


def nextjs(src):
    base = "src/" if src else ""
    out = {k.replace("src/", base, 1) if k.startswith("src/") else k: v for k, v in react().items()
           if k not in ("src/main.tsx", "src/App.tsx")}
    out[base + "app/orders/page.tsx"] = (
        'import { OrderList } from "@/features/orders/components/OrderList";\n'
        'import { listOrders } from "@/features/orders/use-cases/list-orders";\n')
    out[base + "middleware.ts"] = ""
    out["tsconfig.json"] = ('{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}' if src
                            else '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}')
    return out


def typescript():
    return {
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}',
        "src/entry/index.ts": 'import { Hono } from "hono";\nimport { db } from "@/features/orders/adapters/db.js";\n',
        F + "domain/order.ts": 'import { z } from "zod";\nimport { randomUUID } from "node:crypto";\n',
        F + "domain/order.test.ts": 'import { readFileSync } from "node:fs";\n',
        F + "ports.ts": 'import type { Order } from "./domain/order.js";\n',
        F + "use-cases/create-order.ts": 'import type { Orders } from "../ports.js";\n',
        F + "adapters/db.ts": 'import pg from "pg";\nimport type { Orders } from "../ports.js";\nfetch("/x");\n',
        "src/shared/adapters/database.ts": 'import pg from "pg";\n',
    }


def run(stack, files, app_path="."):
    tmp = tempfile.mkdtemp()
    root = make_project(tmp, {"apps": [{"path": app_path, "stack": stack}], "architecture": True},
                        {f"{app_path}/.keep": ""} if app_path != "." else {})
    base = "" if app_path == "." else app_path + "/"
    return check_web(load_config(root), FakeFileSource({base + k: v for k, v in files.items()}, root), WebImports())


class CheckWeb(unittest.TestCase):
    def both(self, stack, files):
        a, b = run(stack, files), run(stack, files, "web")
        self.assertEqual([(v.rule, v.path, v.line, v.problem, v.fix) for v in a],
                         [(v.rule, v.path[4:], v.line, v.problem, v.fix) for v in b])
        return a

    def test_clean_react(self):
        self.assertEqual(self.both("react", react()), [])

    def test_clean_nextjs_with_and_without_src(self):
        self.assertEqual(self.both("nextjs", nextjs(False)), [])
        self.assertEqual(self.both("nextjs", nextjs(True)), [])

    def test_component_imports_api_relative_and_alias(self):
        files = react()
        files[F + "components/OrderList.tsx"] = (
            'import { getOrders } from "../api/orders-api";\n'
            'import { getOrders as g } from "@/features/orders/api/orders-api";\n')
        a, b = self.both("react", files)
        self.assertEqual((a.rule, a.path, a.line), ("layers", F + "components/OrderList.tsx", 1))
        self.assertEqual(b.line, 2)
        self.assertIn("use-cases", a.fix)

    def test_import_type_of_api_is_refused(self):
        files = react()
        files[F + "components/OrderList.tsx"] = 'import type { Order } from "@/features/orders/api/orders-api";\n'
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.line), ("layers", 1))

    def test_component_calls_fetch(self):
        files = react()
        files[F + "components/OrderList.tsx"] = "const a = 1;\nfetch('/x');\nrefetch();\n"
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.path, v.line), ("layers", F + "components/OrderList.tsx", 2))
        self.assertIn("api/", v.fix)

    def test_model_imports_react(self):
        files = react()
        files[F + "model/order.ts"] = 'import { useState } from "react";\n'
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.path, v.line), ("layers", F + "model/order.ts", 1))
        self.assertIn("react", v.problem)

    def test_flat_file(self):
        files = react()
        files[F + "OrderList.tsx"] = ""
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.path, v.line), ("flat", F + "OrderList.tsx", None))
        self.assertIn("orders/{model,use-cases,api,components}", v.fix)

    def test_nextjs_page_imports_api(self):
        files = nextjs(True)
        files["src/app/orders/page.tsx"] = 'import { getOrders } from "@/features/orders/api/orders-api";\n'
        (v,) = self.both("nextjs", files)
        self.assertEqual((v.rule, v.path, v.line), ("layers", "src/app/orders/page.tsx", 1))
        self.assertIn("use-cases", v.fix)

    def test_nextjs_page_without_src_imports_api(self):
        files = nextjs(False)
        files["app/orders/page.tsx"] = 'import { getOrders } from "@/src/x";\nimport "@/features/orders/api";\n'
        files["features/orders/api/index.ts"] = ""
        (v,) = self.both("nextjs", files)
        self.assertEqual((v.path, v.line), ("app/orders/page.tsx", 2))

    def test_folder_and_index_imports_are_placed_by_folder(self):
        files = react()
        files[F + "components/OrderList.tsx"] = (
            'import a from "../api";\nimport b from "../api/index";\nimport c from "../use-cases";\n')
        files[F + "api/index.ts"] = ""
        found = self.both("react", files)
        self.assertEqual([v.line for v in found], [1, 2])

    def test_shared_imports_feature(self):
        files = react()
        files["src/shared/model/utils.ts"] = 'import { x } from "@/features/orders/model/order";\n'
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.line), ("layers", 1))

    def test_other_feature_use_cases(self):
        files = react()
        files["src/features/billing/use-cases/charge.ts"] = 'import { x } from "../../orders/use-cases/list-orders";\n'
        (v,) = self.both("react", files)
        self.assertIn("another feature", v.problem)

    def test_test_without_source(self):
        files = react()
        files[F + "use-cases/refund.test.ts"] = ""
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.path, v.line), ("mirror", F + "use-cases/refund.test.ts", None))
        self.assertIn("refund", v.fix)

    def test_test_and_stories_get_no_layers(self):
        files = react()
        files[F + "components/OrderList.test.tsx"] = 'import a from "../api/orders-api";\nfetch("/x");\n'
        files[F + "components/OrderList.stories.tsx"] = 'import a from "../api/orders-api";\nfetch("/x");\n'
        self.assertEqual(self.both("react", files), [])

    def test_section_divider(self):
        files = react()
        files[F + "model/order.ts"] = "export {};\n// ------ part two\n"
        (v,) = self.both("react", files)
        self.assertEqual((v.rule, v.line), ("sections", 2))

    def test_public_files_are_left_alone(self):
        # Catches: a divider in `public/` (and a mirror-less public test) reported, though layout and
        # naming allow every file under `public/` at the app's root.
        files = react()
        files["public/vendor/x.js"] = "export {};\n// ------ part two\n"
        files["public/a.test.js"] = ""
        self.assertEqual(self.both("react", files), [])
        files["src/public/vendor/x.js"] = "export {};\n// ------ part two\n"
        files["src/public/a.test.js"] = ""
        found = self.both("react", files)
        self.assertEqual([(v.rule, v.path) for v in found],
                         [("mirror", "src/public/a.test.js"), ("sections", "src/public/vendor/x.js")])

    def test_catch_all_paths_still_reports_model_importing_react(self):
        files = react()
        files["tsconfig.json"] = '{"compilerOptions": {"paths": {"*": ["types/*"], "@/*": ["./src/*"]}}}'
        files[F + "model/order.ts"] = 'import { useState } from "react";\nimport z from "../api/orders-api";\n'
        found = self.both("react", files)
        self.assertEqual([v.line for v in found], [1, 2])

    def test_default_alias_without_tsconfig(self):
        files = react()
        del files["tsconfig.json"]
        files[F + "components/OrderList.tsx"] = 'import a from "@/features/orders/api/orders-api";\n'
        (v,) = self.both("react", files)
        self.assertEqual(v.rule, "layers")

    def test_clean_typescript(self):
        self.assertEqual(self.both("typescript", typescript()), [])

    def test_typescript_domain_imports_ports_in_every_spelling(self):
        for spec in ("../ports", "../ports.js", "@/features/orders/ports.js"):
            with self.subTest(spec=spec):
                files = typescript()
                files[F + "domain/order.ts"] = f'import type {{ Orders }} from "{spec}";\n'
                (v,) = self.both("typescript", files)
                self.assertEqual((v.rule, v.path, v.line, v.problem),
                                 ("layers", F + "domain/order.ts", 1, "orders/domain imports orders/ports"))
                self.assertIn("keep domain pure", v.fix)

    def test_typescript_folder_and_entry_imports(self):
        files = typescript()
        files[F + "use-cases/create-order.ts"] = (
            'import a from "../adapters";\nimport b from "../adapters/index.js";\nimport c from "../../../entry";\n')
        found = self.both("typescript", files)
        self.assertEqual([(v.line, v.problem) for v in found], [
            (1, "orders/use-cases imports orders/adapters"), (2, "orders/use-cases imports orders/adapters"),
            (3, "orders/use-cases imports entry")])

    def test_typescript_use_case_calls_fetch(self):
        files = typescript()
        files[F + "use-cases/create-order.ts"] = "const a = 1;\nfetch('/x');\n"
        (v,) = self.both("typescript", files)
        self.assertEqual((v.rule, v.line, v.problem), ("layers", 2, "orders/use-cases calls fetch("))
        self.assertEqual(v.fix, "move the call into adapters/ and reach it through ports.ts")

    def test_typescript_flat_mirror_and_sections(self):
        files = typescript()
        files[F + "routes.ts"] = ""
        files[F + "use-cases/refund.test.ts"] = ""
        files[F + "domain/order.ts"] = "export {};\n// ------ part two\n"
        found = self.both("typescript", files)
        self.assertEqual(sorted((v.rule, v.path) for v in found), [
            ("flat", F + "routes.ts"), ("mirror", F + "use-cases/refund.test.ts"),
            ("sections", F + "domain/order.ts")])


if __name__ == "__main__":
    unittest.main()
