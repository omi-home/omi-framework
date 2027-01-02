"""plans.domain.plan_paths: the path rules of a Modify line."""
import unittest

from omi_board.plans.domain.plan_paths import is_test, own_folder, path_error


class PlanPaths(unittest.TestCase):
    def test_folder_and_dotted_symbol_have_their_own_reasons(self):
        self.assertEqual(path_error("pkg/"), "is a folder, not a file")
        self.assertEqual(path_error("pkg.mod"), "is a dotted symbol, not a file path")
        self.assertEqual(path_error("omi_board.items"), "is a dotted symbol, not a file path")

    def test_a_file_path_is_not_an_error_here(self):
        # A slashed path or a bare word is a file path; a bare dotted name is judged a symbol here
        # (existence, checked first by the use case, is what acquits an existing `go.mod`).
        for path in ("pkg/mod.py", "check", "a/b/c.py"):
            self.assertIsNone(path_error(path), path)

    def test_is_test(self):
        self.assertTrue(is_test("pkg/tests/test_x.py"))
        self.assertTrue(is_test("pkg/test_x.py"))
        self.assertTrue(is_test("pkg/x_test.py"))
        self.assertFalse(is_test("pkg/use_x.py"))
        self.assertFalse(is_test("pkg/foo.py"))

    def test_is_test_knows_companion_test_files_of_other_stacks(self):
        for path in ("pkg/a.test.ts", "pkg/a.spec.jsx", "pkg/a.test.tsx", "pkg/a.spec.mjs",
                     "pkg/a_test.go", "pkg/ATests.cs", "pkg/Tests.cs"):
            with self.subTest(path=path):
                self.assertTrue(is_test(path))
        for path in ("pkg/attest.ts", "pkg/latest.go", "pkg/atest.go"):
            with self.subTest(path=path):
                self.assertFalse(is_test(path))

    def test_own_folder(self):
        self.assertEqual(own_folder("shop/web/a.ts", "shop"), "web/a.ts")
        self.assertEqual(own_folder("shop/__init__.py", "sandbox/shop"), "__init__.py")
        self.assertEqual(own_folder("sandbox/shop/web/a.ts", "sandbox/shop"), "web/a.ts")
        self.assertEqual(own_folder("sandbox/shop/web/b.ts", "sandbox/shop"), "web/b.ts")
        self.assertIsNone(own_folder("web/shop/a.ts", "shop"))
        self.assertIsNone(own_folder("shop", "shop"))
        self.assertIsNone(own_folder("shop/", "shop"))
        self.assertIsNone(own_folder("web/a.ts", "shop"))
        self.assertIsNone(own_folder("web/a.ts", "sandbox/shop"))
        self.assertIsNone(own_folder("sandbox/shop/", "sandbox/shop"))
        self.assertIsNone(own_folder("sandbox/other/a.ts", "sandbox/shop"))


if __name__ == "__main__":
    unittest.main()
