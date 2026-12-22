"""web_layout: places, flat files and mirrored tests for React and Next.js."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.web_layout import WebPlace, web_flat_fix, web_place, web_test_sources

FIX = "{model,use-cases,api,components}"


class WebPlaceTest(unittest.TestCase):
    def test_places(self):
        cases = [
            ("src/features/orders/model/order.ts", "react", WebPlace("feature", "orders", "model")),
            ("features/orders/api/x.ts", "nextjs", WebPlace("feature", "orders", "api")),
            ("src/features/orders/use-cases/a/b.ts", "react", WebPlace("feature", "orders", "use-cases")),
            ("src/features/orders/OrderList.tsx", "react", WebPlace("feature", "orders", None)),
            ("src/shared/components/X.tsx", "react", WebPlace("shared", None, "components")),
            ("shared/model/u.ts", "nextjs", WebPlace("shared", None, "model")),
            ("src/components/ui/button.tsx", "react", WebPlace("ui", None, None)),
            ("src/main.tsx", "react", WebPlace("entry", None, None)),
            ("src/App.tsx", "react", WebPlace("entry", None, None)),
            ("src/index.ts", "react", WebPlace("entry", None, None)),
            ("app/orders/page.tsx", "nextjs", WebPlace("entry", None, None)),
            ("src/app/orders/page.tsx", "nextjs", WebPlace("entry", None, None)),
            ("middleware.ts", "nextjs", WebPlace("entry", None, None)),
            ("proxy.ts", "nextjs", WebPlace("entry", None, None)),
            ("src/proxy.js", "nextjs", WebPlace("entry", None, None)),
            ("src/instrumentation.ts", "nextjs", WebPlace("entry", None, None)),
        ]
        for rel, stack, want in cases:
            with self.subTest(rel=rel):
                self.assertEqual(web_place(rel, stack), want)

    def test_none(self):
        for rel, stack in [
            ("vite.config.ts", "react"), ("next.config.mjs", "nextjs"), ("src/vite-env.d.ts", "react"),
            ("next-env.d.ts", "nextjs"), ("src/features/orders/e2e/x.ts", "react"),
            ("tests/x.ts", "react"), ("src/lib/x.ts", "react"), ("src/app/x.tsx", "react"),
        ]:
            with self.subTest(rel=rel):
                self.assertIsNone(web_place(rel, stack))


class WebFlatTest(unittest.TestCase):
    def test_flat(self):
        for rel, want in [
            ("src/features/orders/OrderList.tsx", f"move into orders/{FIX}/"),
            ("src/features/orders/utils/x.ts", f"move into orders/{FIX}/"),
            ("features/orders/x.ts", f"move into orders/{FIX}/"),
            ("src/shared/x.ts", f"move into shared/{FIX}/"),
            ("src/shared/utils/x.ts", f"move into shared/{FIX}/"),
        ]:
            with self.subTest(rel=rel):
                self.assertEqual(web_flat_fix(rel, "react"), want)

    def test_not_flat(self):
        for rel in [
            "src/features/orders/model/order.ts", "src/features/orders/components/a/B.tsx",
            "src/components/ui/button.tsx", "src/features/orders/e2e/x.ts", "src/shared/e2e/x.ts",
            "src/app/orders/page.tsx", "src/main.tsx", "src/shared/model/utils.ts", "src/features/orders/x.d.ts",
        ]:
            with self.subTest(rel=rel):
                self.assertIsNone(web_flat_fix(rel, "nextjs" if "app/" in rel else "react"))

    def test_ui_is_not_flat(self):
        self.assertIsNone(web_flat_fix("components/ui/button.tsx", "nextjs"))


class WebTestSourcesTest(unittest.TestCase):
    def test_sources(self):
        base = "src/features/orders/components/OrderList"
        self.assertEqual(web_test_sources(base + ".test.tsx"), [base + e for e in (".ts", ".tsx", ".js", ".jsx")])
        self.assertEqual(web_test_sources(base + ".spec.ts")[1], base + ".tsx")

    def test_none(self):
        for rel in ["src/features/orders/api/x.ts", "src/components/ui/button.test.tsx",
                    "src/features/orders/e2e/x.test.ts", "tests/x.test.ts", "src/x.test.css"]:
            with self.subTest(rel=rel):
                self.assertEqual(web_test_sources(rel), [])


if __name__ == "__main__":
    unittest.main()
