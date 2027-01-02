"""typescript_layout: places and flat files of a TypeScript API."""
import unittest

import helpers  # noqa: F401

from omi_lint.architecture.domain.typescript_layout import typescript_flat_fix, typescript_place
from omi_lint.architecture.domain.web_layout import WebPlace

F = "src/features/orders/"
FIX = "{domain,use-cases,adapters}/ or ports.ts"


class TypescriptPlaceTest(unittest.TestCase):
    def test_places(self):
        cases = [
            (F + "domain/order.ts", WebPlace("feature", "orders", "domain")),
            (F + "domain/ports.ts", WebPlace("feature", "orders", "domain")),
            (F + "use-cases/a/b.ts", WebPlace("feature", "orders", "use-cases")),
            (F + "adapters", WebPlace("feature", "orders", "adapters")),
            (F + "ports.ts", WebPlace("feature", "orders", "ports")),
            (F + "ports", WebPlace("feature", "orders", "ports")),
            (F + "ports.js", WebPlace("feature", "orders", "ports")),
            (F + "routes.ts", WebPlace("feature", "orders", None)),
            (F + "ports/order.ts", WebPlace("feature", "orders", None)),
            ("src/shared/ports.ts", WebPlace("shared", None, "ports")),
            ("src/shared/adapters/database.ts", WebPlace("shared", None, "adapters")),
            ("src/shared/x.ts", WebPlace("shared", None, None)),
            ("src/entry/index.ts", WebPlace("entry", None, None)),
            ("src/entry/http/routes.ts", WebPlace("entry", None, None)),
            ("src/entry", WebPlace("entry", None, None)),
        ]
        for rel, want in cases:
            with self.subTest(rel=rel):
                self.assertEqual(typescript_place(rel, "typescript"), want)

    def test_none(self):
        for rel in ("", "vitest.config.ts", "src/env.d.ts", F + "orders.d.ts", F + "ports.test.ts",
                    F + "domain/order.spec.ts", "tests/helpers/db.ts", F + "test/x.ts", F + "e2e/x.ts",
                    "src/lib/x.ts", "lib/shared/domain/x.ts", "features/orders/domain/order.ts",
                    "express", "src/features"):
            with self.subTest(rel=rel):
                self.assertIsNone(typescript_place(rel, "typescript"))

    def test_other_stack(self):
        self.assertIsNone(typescript_place(F + "domain/order.ts", "react"))


class TypescriptFlatTest(unittest.TestCase):
    def test_flat(self):
        for rel, home in [
            (F + "routes.ts", "orders"), (F + "utils/x.ts", "orders"), (F + "ports.js", "orders"),
            (F + "ports.tsx", "orders"), (F + "ports/order.ts", "orders"),
            ("src/features/x.ts", "<feature>"),
            ("src/shared/x.ts", "shared"), ("src/shared/ports.js", "shared"),
        ]:
            with self.subTest(rel=rel):
                self.assertEqual(typescript_flat_fix(rel, "typescript"), f"move into {home}/{FIX}")

    def test_not_flat(self):
        for rel in (F + "ports.ts", "src/shared/ports.ts", F + "domain/order.ts", F + "use-cases/create.ts",
                    F + "adapters/a/db.ts", F + "ports.test.ts", F + "x.d.ts", F + "test/x.ts",
                    F + "adapters/query.sql", F + "README.md", "src/entry/index.ts", "vitest.config.ts"):
            with self.subTest(rel=rel):
                self.assertIsNone(typescript_flat_fix(rel, "typescript"))


if __name__ == "__main__":
    unittest.main()
