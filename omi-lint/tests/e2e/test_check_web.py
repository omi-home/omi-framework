"""omi-check on React and Next.js projects, end to end."""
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

    def test_architecture_off_prints_ok(self):
        files = {**REACT, F + "OrderList.tsx": ""}
        code, out = run_main(["--root", str(self.project("react", files, architecture=False))])
        self.assertEqual(code, 0)
        self.assertIn("omi-check: OK", out)


if __name__ == "__main__":
    unittest.main()
