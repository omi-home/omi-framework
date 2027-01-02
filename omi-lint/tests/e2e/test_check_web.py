"""omi-check on React, Next.js and TypeScript API projects, end to end."""
import tempfile
import unittest

from helpers import make_project, run_main

F = "web/src/features/orders/"
REACT = {
    "web/src/main.tsx": 'import App from "./App";\n',
    "web/src/App.tsx": "",
    F + "model/order.ts": "export type Order = { id: string };\n",
    F + "api/orders-api.ts": "export const get = () => 1;\n",
    F + "use-cases/list-orders.ts": 'import { get } from "../api/orders-api";\n',
    F + "components/OrderList.tsx": 'import { x } from "../use-cases/list-orders";\n',
}
NEXT = {k: v for k, v in REACT.items() if "main.tsx" not in k and "App.tsx" not in k}
NEXT["web/src/app/orders/page.tsx"] = 'import { x } from "@/features/orders/use-cases/list-orders";\n'

O = "api/src/features/orders/"
API = {
    "api/src/entry/index.ts": 'import { Hono } from "hono";\nimport { db } from "@/features/orders/adapters/db.js";\n',
    O + "domain/order.ts": "export type Order = { id: string };\n",
    O + "ports.ts": 'import type { Order } from "./domain/order.js";\n',
    O + "use-cases/create-order.ts": 'import type { Orders } from "../ports.js";\n',
    O + "adapters/db.ts": 'import pg from "pg";\nimport type { Orders } from "../ports.js";\n',
}


class CheckWebE2E(unittest.TestCase):
    def project(self, stack, files, architecture=True):
        return make_project(tempfile.mkdtemp(), {"apps": [{"path": "web", "stack": stack}], "architecture": architecture},
                            files)

    def test_clean_projects_are_ok(self):
        for stack, files in (("react", REACT), ("nextjs", NEXT)):
            code, out = run_main(["--root", str(self.project(stack, files))])
            self.assertEqual(code, 0, out)
            self.assertIn("omi-check: OK", out)

    def test_component_importing_api_exits_1(self):
        files = {**REACT, F + "components/OrderList.tsx": 'import { get } from "@/features/orders/api/orders-api";\n'}
        code, out = run_main(["--root", str(self.project("react", files))])
        self.assertEqual(code, 1)
        self.assertIn(f"{F}components/OrderList.tsx:1: [layers]", out)

    def test_page_importing_api_exits_1(self):
        files = {**NEXT, "web/src/app/orders/page.tsx": 'import { get } from "@/features/orders/api/orders-api";\n'}
        code, out = run_main(["--root", str(self.project("nextjs", files))])
        self.assertEqual(code, 1)
        self.assertIn("web/src/app/orders/page.tsx:1: [layers]", out)

    def api(self, files):
        return make_project(tempfile.mkdtemp(), {"apps": [{"path": "api", "stack": "typescript"}],
                                                 "architecture": True}, files)

    def test_typescript_api_clean(self):
        code, out = run_main(["--root", str(self.api(API))])
        self.assertEqual(code, 0, out)
        self.assertIn("omi-check: OK", out)

    def test_typescript_api_faults_exit_1(self):
        files = {**API, O + "use-cases/create-order.ts": 'import { db } from "../adapters/db.js";\n',
                 O + "domain/order.ts": 'import { readFileSync } from "node:fs";\n', O + "routes.ts": ""}
        code, out = run_main(["--root", str(self.api(files))])
        self.assertEqual(code, 1)
        self.assertIn(f"{O}use-cases/create-order.ts:1: [layers] orders/use-cases imports orders/adapters", out)
        self.assertIn(f"{O}domain/order.ts:1: [layers] orders/domain imports fs (Node I/O)", out)
        self.assertIn(f"{O}routes.ts: [flat]", out)
        self.assertIn("omi-check: 3 new violation(s)", out)

    def test_typescript_plan_with_a_flat_file_exits_1(self):
        root = self.api(API)
        plan = root / "plan.md"
        plan.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                        f"- Create: `{O}routes.ts`\n- Create: `{O}adapters/mail.ts`\n", encoding="utf-8")
        code, out = run_main(["--root", str(root), "--plan", str(plan)])
        self.assertEqual(code, 1, out)
        self.assertEqual(out.strip(), f"Task 1: {O}routes.ts: file outside a layer folder: flat → "
                                      "move into orders/{domain,use-cases,adapters}/ or ports.ts")

    def test_architecture_off_prints_ok(self):
        files = {**REACT, F + "OrderList.tsx": ""}
        code, out = run_main(["--root", str(self.project("react", files, architecture=False))])
        self.assertEqual(code, 0)
        self.assertIn("omi-check: OK", out)


if __name__ == "__main__":
    unittest.main()
