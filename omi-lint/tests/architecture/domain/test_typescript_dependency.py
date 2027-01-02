"""typescript_dependency: the layer table of a TypeScript API, an allowed and a refused case per row."""
import unittest

import helpers  # noqa: F401

from omi_lint.architecture.domain.typescript_dependency import (
    typescript_fetch_problem, typescript_fix, typescript_problem,
)
from omi_lint.architecture.domain.web_layout import WebPlace


def f(layer, feature="orders"):
    return WebPlace("feature", feature, layer)


def s(layer):
    return WebPlace("shared", None, layer)


DOMAIN, PORTS, UC, ADAPTERS = f("domain"), f("ports"), f("use-cases"), f("adapters")
ENTRY = WebPlace("entry", None, None)

PURE_FIX = "keep domain pure: move the call into adapters/ and reach it through ports.ts"
CALL_FIX = "move the call into adapters/ and reach it through ports.ts"
PORTS_FIX = "keep ports.ts to interfaces over domain types: move the code that needs it into adapters/"
ADAPTER_FIX = "name what you need in ports.ts and let entry/ pass the adapter in"
OTHER_FIX = "import the other feature's domain or ports.ts, or move the shared code into shared/"
ENTRY_FIX = "entry/ wires the parts: pass the value in"
SHARED_FIX = "move the shared code out of the feature into shared/, or pass the value in"

ALLOWED = [
    (DOMAIN, DOMAIN), (DOMAIN, s("domain")), (DOMAIN, f("domain", "billing")),
    (PORTS, DOMAIN), (PORTS, f("ports", "billing")),
    (UC, DOMAIN), (UC, PORTS), (UC, UC), (UC, s("use-cases")),
    (UC, f("domain", "billing")), (UC, f("ports", "billing")),
    (ADAPTERS, DOMAIN), (ADAPTERS, PORTS), (ADAPTERS, UC), (ADAPTERS, s("adapters")),
    (ADAPTERS, f("domain", "billing")), (ADAPTERS, f("ports", "billing")),
    (ENTRY, DOMAIN), (ENTRY, PORTS), (ENTRY, UC), (ENTRY, ADAPTERS), (ENTRY, ENTRY), (ENTRY, s("adapters")),
    (s("adapters"), s("domain")),
]
REFUSED = [
    (DOMAIN, UC, "orders/domain imports orders/use-cases", PURE_FIX),
    (DOMAIN, ADAPTERS, "orders/domain imports orders/adapters", PURE_FIX),
    (DOMAIN, PORTS, "orders/domain imports orders/ports", PURE_FIX),
    (DOMAIN, f("ports", "billing"), "orders/domain imports billing/ports", PURE_FIX),
    (DOMAIN, ENTRY, "orders/domain imports entry", ENTRY_FIX),
    (PORTS, UC, "orders/ports imports orders/use-cases", PORTS_FIX),
    (PORTS, ADAPTERS, "orders/ports imports orders/adapters", PORTS_FIX),
    (PORTS, ENTRY, "orders/ports imports entry", ENTRY_FIX),
    (UC, ADAPTERS, "orders/use-cases imports orders/adapters", ADAPTER_FIX),
    (UC, s("adapters"), "orders/use-cases imports shared/adapters", ADAPTER_FIX),
    (UC, ENTRY, "orders/use-cases imports entry", ENTRY_FIX),
    (ADAPTERS, ENTRY, "orders/adapters imports entry", ENTRY_FIX),
    (UC, f("use-cases", "billing"), "orders/use-cases imports billing/use-cases (another feature)", OTHER_FIX),
    (UC, f("adapters", "billing"), "orders/use-cases imports billing/adapters", OTHER_FIX),
    (ADAPTERS, f("use-cases", "billing"), "orders/adapters imports billing/use-cases (another feature)", OTHER_FIX),
    (ADAPTERS, f("adapters", "billing"), "orders/adapters imports billing/adapters (another feature)", OTHER_FIX),
    (s("domain"), DOMAIN, "shared/domain imports orders/domain (a feature)", SHARED_FIX),
    (s("adapters"), PORTS, "shared/adapters imports orders/ports (a feature)", SHARED_FIX),
    (s("use-cases"), s("adapters"), "shared/use-cases imports shared/adapters", ADAPTER_FIX),
]
LIBRARIES = [
    ("node:fs", "fs (Node I/O)"), ("fs/promises", "fs (Node I/O)"), ("axios", "axios (HTTP client)"),
    ("hono/cors", "hono (web framework)"), ("express", "express (web framework)"),
    ("pg", "pg (database driver)"), ("drizzle-orm/pg-core", "drizzle-orm (database driver)"),
    ("@prisma/client", "@prisma/client (database driver)"),
]


class TypescriptProblemTest(unittest.TestCase):
    def test_allowed(self):
        for src, dst in ALLOWED:
            with self.subTest(src=src, dst=dst):
                self.assertIsNone(typescript_problem(src, "x", dst))

    def test_refused_with_fix(self):
        for src, dst, problem, fix in REFUSED:
            with self.subTest(src=src, dst=dst):
                self.assertEqual(typescript_problem(src, "x", dst), problem)
                self.assertEqual(typescript_fix(src, dst), fix)

    def test_libraries_refused_in_the_inner_layers(self):
        for src, fix in ((DOMAIN, PURE_FIX), (PORTS, CALL_FIX), (UC, CALL_FIX), (s("domain"), PURE_FIX)):
            for spec, text in LIBRARIES:
                with self.subTest(src=src, spec=spec):
                    name = f"{src.feature or 'shared'}/{src.layer}"
                    self.assertEqual(typescript_problem(src, spec, None), f"{name} imports {text}")
                    self.assertEqual(typescript_fix(src, None), fix)

    def test_libraries_allowed(self):
        for src in (ADAPTERS, ENTRY, s("adapters")):
            for spec, _ in LIBRARIES:
                with self.subTest(src=src, spec=spec):
                    self.assertIsNone(typescript_problem(src, spec, None))
        for src in (DOMAIN, PORTS, UC):
            for spec in ("node:crypto", "zod"):
                with self.subTest(src=src, spec=spec):
                    self.assertIsNone(typescript_problem(src, spec, None))


class FetchTest(unittest.TestCase):
    def test_fetch(self):
        for src in (ADAPTERS, ENTRY, s("adapters")):
            with self.subTest(src=src):
                self.assertIsNone(typescript_fetch_problem(src))
        for src, name in ((DOMAIN, "orders/domain"), (PORTS, "orders/ports"), (UC, "orders/use-cases"),
                          (s("use-cases"), "shared/use-cases")):
            with self.subTest(src=src):
                self.assertEqual(typescript_fetch_problem(src), f"{name} calls fetch(")


if __name__ == "__main__":
    unittest.main()
