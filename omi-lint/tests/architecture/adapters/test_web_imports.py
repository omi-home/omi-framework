"""WebImports: imports and fetch calls of TypeScript texts."""
import unittest

import helpers  # noqa: F401

from omi_lint.architecture.adapters.web_imports import WebImports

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

    def test_interface_method_signature_gives_nothing(self):
        text = "export interface RateSource {\n  fetch(currency: string): Promise<Rate>;\n}"
        self.assertEqual(R.fetch_calls(text), [])

    def test_interface_method_after_other_members_gives_nothing(self):
        for prev in ("list(): Promise<Rate>", "list(): void", "list(): Rate[]"):
            with self.subTest(prev=prev):
                text = (f"export interface RateSource {{\n  {prev}\n"
                        "  fetch(currency: string): Promise<Rate>\n}")
                self.assertEqual(R.fetch_calls(text), [])

    def test_comment_lines_above_method_give_nothing(self):
        for above in ("/** The rate of today. */", "list(): void; // all rates."):
            with self.subTest(above=above):
                text = (f"export interface RateSource {{\n  {above}\n"
                        "  fetch(currency: string): Promise<Rate>;\n}")
                self.assertEqual(R.fetch_calls(text), [])

    def test_ternary_await_fetch_is_a_call(self):
        self.assertEqual(R.fetch_calls("ok ? await fetch(a) : null"), [1])

    def test_ternary_fetch_variants_are_calls(self):
        for text in ("queryFn: id ? () => fetch(url) : undefined",
                     "ok ? cached || fetch(a) : null",
                     "ok ? a : fetch(b)"):
            with self.subTest(text=text):
                self.assertEqual(R.fetch_calls(text), [1])

    def test_ternary_fetch_after_comment_is_a_call(self):
        self.assertEqual(R.fetch_calls("ok ? /* new */ fetch(a) : null"), [1])

    def test_class_method_definition_gives_nothing(self):
        text = "class RateSource {\n  async fetch(a: () => void,\n    b: string) {\n  }\n}"
        self.assertEqual(R.fetch_calls(text), [])

    def test_await_fetch_assignment_is_a_call(self):
        self.assertEqual(R.fetch_calls("const r = await fetch(url);"), [1])

    def test_return_ternary_fetch_is_a_call(self):
        self.assertEqual(R.fetch_calls("return ok ? fetch(a) : null;"), [1])

    def test_multiline_ternary_fetch_reports_fetch_line(self):
        self.assertEqual(R.fetch_calls("ok ?\n  fetch(a)\n  : null"), [2])

    def test_fetch_in_if_block_is_a_call(self):
        self.assertEqual(R.fetch_calls("if (ok) { fetch(a); }"), [1])

    def test_line_start_fetch_with_then_is_a_call(self):
        self.assertEqual(R.fetch_calls("fetch(url)\n  .then(x)"), [1])

    def test_member_and_comment_fetch_are_no_calls(self):
        self.assertEqual(R.fetch_calls("store.fetch(a)\n// fetch(a)"), [])

    def test_unclosed_bracket_is_a_call(self):
        self.assertEqual(R.fetch_calls("fetch(a"), [1])

    def test_call_after_regex_quote_and_string_comment(self):
        self.assertEqual(R.fetch_calls("const q = /'/;\nconst g = 'src/*';\nawait fetch(a);"), [3])

    def test_call_after_jsx_apostrophe_and_string_comment(self):
        text = "const t = <p>Don't</p>;\nconst g = 'src/*';\nawait fetch(a);"
        self.assertEqual(R.fetch_calls(text), [3])

    def test_two_calls_on_one_line_report_once(self):
        self.assertEqual(R.fetch_calls("ok ? fetch(a) : fetch(b)"), [1])

    def test_signature_and_call_on_one_line_report_once(self):
        self.assertEqual(R.fetch_calls("interface A { fetch(a: string): P } const r = fetch(b);"), [1])

    def test_operator_in_line_comment_above_member_gives_nothing(self):
        text = "interface A {\n  a: string // or b |\n  fetch(a: string): P\n}"
        self.assertEqual(R.fetch_calls(text), [])

    def test_close_bracket_in_member_string_gives_nothing(self):
        text = "interface A {\n  fetch(a: ')'): P\n}"
        self.assertEqual(R.fetch_calls(text), [])

    def test_call_after_url_string(self):
        self.assertEqual(R.fetch_calls("x('http://a'); fetch(b)"), [1])

    def test_signature_after_bogus_quotes_gives_nothing(self):
        text = "const q = /'/;\nconst g = 'src/*';\ninterface A {\n  fetch(a: string): P\n}"
        self.assertEqual(R.fetch_calls(text), [])

    def test_fetch_in_mid_line_comment_is_reported(self):
        self.assertEqual(R.fetch_calls("x(); /* fetch(a) */"), [1])

    def test_blanked_bracket_is_a_call(self):
        text = "const r = /https?:\\/\\//.test(u) ? await fetch(u) : null;\nif (r) {\n}"
        self.assertEqual(R.fetch_calls(text), [1])


class Aliases(unittest.TestCase):
    def test_reads_tsconfig(self):
        self.assertEqual(R.aliases('{"compilerOptions": {"paths": {"#/*": ["./app/*"]}}}', False), {"#/": "app/"})


if __name__ == "__main__":
    unittest.main()
