"""WebImports: imports and fetch calls of TypeScript texts."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.adapters.web_imports import WebImports

A = {"@/": "src/"}
R = WebImports()
FILE = "src/features/orders/components/OrderList.tsx"


class Imports(unittest.TestCase):
    def test_static_multiline_dynamic_type_and_reexport(self):
        text = (
            'import { a } from "@/features/orders/api/orders-api";\n'
            'import {\n  b,\n  c,\n} from "../use-cases/list";\n'
            'const m = await import("@/shared/model/x");\n'
            'import type { Order } from "../model/order";\n'
            'export { d } from "react";\n'
        )
        self.assertEqual(R.imports(text, FILE, A), [
            (1, "src/features/orders/api/orders-api"),
            (5, "src/features/orders/use-cases/list"),
            (6, "src/shared/model/x"),
            (7, "src/features/orders/model/order"),
            (8, "react"),
        ])

    def test_alias_and_relative_give_the_same_path(self):
        a = R.imports('import x from "@/features/orders/api/orders-api"', FILE, A)
        b = R.imports('import x from "../api/orders-api"', FILE, A)
        self.assertEqual(a, b)

    def test_longest_alias_wins(self):
        out = R.imports('import x from "@/lib/y"', FILE, {"@/": "src/", "@/lib/": "src/shared/"})
        self.assertEqual(out, [(1, "src/shared/y")])

    def test_alias_is_never_applied_to_a_relative_specifier(self):
        text = 'import a from "react";\nimport b from "../api/z";\n'
        self.assertEqual(R.imports(text, FILE, {"src/": "x/", "re": "y/"}),
                         [(1, "y/act"), (2, "src/features/orders/api/z")])

    def test_aliased_and_relative_dynamic_imports_on_one_line(self):
        text = 'await Promise.all([import("@/features/b/api/x"), import("./y")]);\n'
        self.assertEqual(R.imports(text, FILE, A),
                         [(1, "src/features/b/api/x"), (1, "src/features/orders/components/y")])

    def test_scoped_package_is_not_an_alias(self):
        self.assertEqual(R.imports('import x from "@scope/pkg"', FILE, A), [(1, "@scope/pkg")])


class FetchCalls(unittest.TestCase):
    def test_global_fetch_counts(self):
        self.assertEqual(R.fetch_calls("a\nconst r = await fetch('/x');\nfetch (url)\n"), [2, 3])

    def test_look_alikes_give_nothing(self):
        text = "refetch();\nrouter.fetch(x);\nfunction fetchOrders() {}\n"
        self.assertEqual(R.fetch_calls(text), [])

    def test_comment_lines_give_nothing(self):
        self.assertEqual(R.fetch_calls("// fetch(x)\n  /* fetch(x)\n * fetch(x)\n"), [])


class Aliases(unittest.TestCase):
    def test_reads_tsconfig(self):
        self.assertEqual(R.aliases('{"compilerOptions": {"paths": {"#/*": ["./app/*"]}}}', False), {"#/": "app/"})


if __name__ == "__main__":
    unittest.main()
