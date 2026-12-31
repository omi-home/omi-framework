"""go_layout: places, flat files, test sources."""
import unittest

import helpers  # noqa: F401

from omi_lint.architecture.domain.go_layout import (
    GoPlace, go_flat_fix, go_expected_test, go_place, go_test_sources, has_build_tag,
)


class GoPlaceTest(unittest.TestCase):
    def test_places(self):
        for rel, want in (
            ("cmd/api/main.go", GoPlace("entry", None, None)),
            ("internal/orders/domain/order.go", GoPlace("feature", "orders", "domain")),
            ("internal/orders/usecase/create_order.go", GoPlace("feature", "orders", "usecase")),
            ("internal/orders/adapter/postgres/repository.go", GoPlace("feature", "orders", "adapter", "postgres")),
            ("internal/orders/adapter/postgres/db/q.go", GoPlace("feature", "orders", "adapter", "postgres")),
            ("internal/orders/adapter/postgres", GoPlace("feature", "orders", "adapter", "postgres")),
            ("internal/orders/adapter/x.go", GoPlace("feature", "orders", "adapter", None)),
            ("internal/orders/service.go", GoPlace("feature", "orders", None)),
            ("internal/platform/domain/money.go", GoPlace("platform", None, "domain")),
            ("internal/platform/config.go", GoPlace("platform", None, "adapter")),
        ):
            with self.subTest(rel):
                self.assertEqual(go_place(rel), want)

    def test_outside(self):
        for rel in ("main.go", "pkg/x/y.go", "internal/x.go", ""):
            with self.subTest(rel):
                self.assertIsNone(go_place(rel))


class FlatTest(unittest.TestCase):
    def test_flat(self):
        self.assertEqual(go_flat_fix("internal/orders/service.go"),
                         "move into orders/{domain,usecase,adapter/<technology>}/")
        self.assertEqual(go_flat_fix("internal/orders/util/x.go"),
                         "move into orders/{domain,usecase,adapter/<technology>}/")
        self.assertEqual(go_flat_fix("internal/orders/adapter/x.go"), "move into orders/adapter/<technology>/")

    def test_well_placed(self):
        for rel in ("internal/orders/domain/order.go", "internal/orders/adapter/postgres/r.go",
                    "internal/platform/config.go", "internal/orders/e2e/flow_test.go", "cmd/api/main.go", "internal/orders/README.md"):
            with self.subTest(rel):
                self.assertIsNone(go_flat_fix(rel))


class TestSourceTest(unittest.TestCase):
    def test_source(self):
        self.assertEqual(go_test_sources("internal/orders/usecase/create_order_test.go"),
                         ["internal/orders/usecase/create_order.go"])

    def test_internal_test_sources(self):
        self.assertEqual(go_test_sources("internal/a/domain/x_internal_test.go"),
                         ["internal/a/domain/x_internal.go", "internal/a/domain/x.go"])

    def test_internal_name_source(self):
        self.assertEqual(go_test_sources("internal/a/domain/internal_test.go"),
                         ["internal/a/domain/internal.go"])

    def test_none(self):
        for rel in ("internal/orders/usecase/create_order.go", "cmd/api/main_test.go",
                    "internal/a/domain/export_test.go", "internal/a/domain/helpers_test.go",
                    "internal/a/domain/fake_repo_test.go", "internal/a/e2e/flow_test.go"):
            with self.subTest(rel):
                self.assertEqual(go_test_sources(rel), [])


class BuildTagTest(unittest.TestCase):
    def test_tag_before_package(self):
        for text in ("//go:build integration\npackage domain\n",
                     "// Copyright x\n//go:build integration && linux\n\npackage domain\n"):
            with self.subTest(text=text):
                self.assertTrue(has_build_tag(text))

    def test_no_tag(self):
        for text in ("package domain\n",
                     "package domain\nvar s = \"//go:build x\"\n",
                     "package domain\n//go:build x\n",
                     " //go:build x\npackage domain\n",
                     "//go:buildx\npackage domain\n"):
            with self.subTest(text=text):
                self.assertFalse(has_build_tag(text))


class GoExpectedTestTest(unittest.TestCase):
    def test_source_gives_test_beside_it(self):
        self.assertEqual(go_expected_test("internal/orders/usecase/a.go"),
                         "internal/orders/usecase/a_test.go")

    def test_exempt_and_test_files_give_none(self):
        for rel in ("a_test.go", "internal/o/domain/ports.go", "internal/o/domain/doc.go",
                    "x.gen.go", "x_gen.go", "q.sql.go", "m.pb.go", "README.md"):
            with self.subTest(rel=rel):
                self.assertIsNone(go_expected_test(rel))


if __name__ == "__main__":
    unittest.main()
