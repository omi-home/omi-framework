"""python_tests: duplicate and hidden tests in one file's text, and those a change adds."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain import python_tests


class PythonTests(unittest.TestCase):
    def test_duplicate_tests_finds_copy_and_ignores_docstring(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                '    """A different docstring."""\n'
                "    assert f(1) == 2\n")
        self.assertEqual(python_tests.duplicate_tests(text), [("test_two", "test_one")])

    def test_duplicate_tests_differs_by_literal_not_duplicate(self):
        text = ("def test_one():\n"
                "    assert f(1) == 2\n"
                "\n"
                "def test_two():\n"
                "    assert f(1) == 3\n")
        self.assertEqual(python_tests.duplicate_tests(text), [])

    def test_duplicate_tests_same_body_in_different_classes_not_duplicate(self):
        text = ("class TestA(Base):\n    def test_roundtrip(self):\n        self.check()\n\n"
                "class TestB(Base):\n    def test_roundtrip(self):\n        self.check()\n")
        self.assertEqual(python_tests.duplicate_tests(text), [])

    def test_duplicate_tests_same_class_uses_qualified_names(self):
        text = ("class TestA(Base):\n    def test_y(self):\n        self.check()\n\n"
                "    def test_x(self):\n        self.check()\n")
        self.assertEqual(python_tests.duplicate_tests(text), [("TestA.test_x", "TestA.test_y")])

    def test_hidden_tests_lists_uncollectable_defs(self):
        # Catches: a test under `if __name__` or inside a function passing as collected.
        text = ("def test_a():\n    pass\n\n"
                "class Foo:\n    def test_b(self):\n        pass\n\n"
                "if __name__ == \"__main__\":\n    def test_c():\n        pass\n    unittest.main()\n\n"
                "def helper():\n    def test_d():\n        pass\n    async def test_f():\n        pass\n\n"
                "class Foo:\n    class Bar:\n        def test_e(self):\n            pass\n")
        self.assertEqual(python_tests.hidden_tests(text),
                         [("test_c", 9), ("test_d", 14), ("test_f", 16), ("test_e", 21)])

    def test_hidden_tests_other_module_blocks_are_collected(self):
        # Catches: a test under a platform `if` or try/else (run on import, so collected) refused.
        text = ("if sys.platform == \"linux\":\n    def test_x():\n        pass\n\n"
                "try:\n    import y\nexcept ImportError:\n    pass\nelse:\n    def test_y():\n        pass\n")
        self.assertEqual(python_tests.hidden_tests(text), [])

    def test_hidden_tests_match_try_star_and_main_else_are_collected(self):
        # Catches: match cases, try/except* and the else of an `if __name__` guard (all run on import) refused.
        text = ("match x:\n    case 1:\n        def test_m():\n            pass\n\n"
                "try:\n    pass\nexcept* ValueError:\n    def test_t():\n        pass\n\n"
                "if __name__ == \"__main__\":\n    pass\nelse:\n    def test_o():\n        pass\n")
        self.assertEqual(python_tests.hidden_tests(text), [])

    def test_hidden_tests_class_body_blocks_are_collected(self):
        # Catches: a test under an `if`/try block in a class body refused, though pytest collects it.
        text = ("class T(unittest.TestCase):\n    if sys.version_info >= (3, 8):\n        def test_new(self):\n            pass\n\n"
                "class V:\n    try:\n        import y\n    except ImportError:\n        pass\n    else:\n"
                "        def test_json(self):\n            pass\n")
        self.assertEqual(python_tests.hidden_tests(text), [])

    def test_hidden_tests_nested_class_in_class_stays_hidden(self):
        text = "class T:\n    class U:\n        def test_e(self):\n            pass\n"
        self.assertEqual(python_tests.hidden_tests(text), [("test_e", 3)])

    def test_hidden_tests_main_guard_needs_eq(self):
        # Catches: `if __name__ != "__main__":` (runs on import) reported as hidden.
        text = "if __name__ != \"__main__\":\n    def test_x():\n        pass\n"
        self.assertEqual(python_tests.hidden_tests(text), [])

    def test_hidden_tests_main_guard_noteq_else_is_hidden(self):
        # Catches: the `else` of `if __name__ != "__main__":` (script-only) reported as collected.
        text = "if __name__ != \"__main__\":\n    pass\nelse:\n    def test_x():\n        pass\n"
        self.assertEqual(python_tests.hidden_tests(text), [("test_x", 4)])

    def test_hidden_tests_unparsable_is_empty(self):
        self.assertEqual(python_tests.hidden_tests("def test_a(:\n"), [])


class NewDuplicates(unittest.TestCase):
    def test_reports_new_duplicates(self):
        body = "def test_one():\n    assert f(1) == 2\n"
        copy = body + "\ndef test_one_copy():\n    assert f(1) == 2\n"
        self.assertEqual(python_tests.new_duplicates(body, copy), [("test_one_copy", "test_one")])

    def test_duplicate_already_on_base_not_reported(self):
        # Base already had the duplicate pair; branch changes other lines only.
        body = ("def test_one():\n    assert f(1) == 2\n\n"
                "def test_one_copy():\n    assert f(1) == 2\n")
        self.assertEqual(python_tests.new_duplicates(body, body + "# comment\n"), [])

    def test_renamed_duplicate_pair_is_not_new(self):
        # Catches: a pair already on the base reported as new once both of its tests are renamed.
        base = "def test_a():\n    assert f(1)\n\ndef test_b():\n    assert f(1)\n"
        branch = base.replace("test_a", "test_c").replace("test_b", "test_d")
        self.assertEqual(python_tests.new_duplicates(base, branch), [])

    def test_reports_only_new_duplicate_not_base_pair(self):
        # Base has pair (test_z, test_y) at end; branch adds test_b copying test_a near top.
        # Old branch_pairs[len(base_pairs):] would report the pre-existing (test_z, test_y).
        base = ("def test_a():\n    assert f(1) == 2\n\n"
                "def test_y():\n    assert g(3) == 4\n\n"
                "def test_z():\n    assert g(3) == 4\n")
        branch = ("def test_a():\n    assert f(1) == 2\n\n"
                  "def test_b():\n    assert f(1) == 2\n\n"
                  "def test_y():\n    assert g(3) == 4\n\n"
                  "def test_z():\n    assert g(3) == 4\n")
        self.assertEqual(python_tests.new_duplicates(base, branch), [("test_b", "test_a")])

    def test_own_copy_reported(self):
        seed = "def test_one():\n    assert f(1) == 2\n"
        own = seed + "\ndef test_own():\n    assert f(1) == 2\n"
        self.assertEqual(python_tests.new_duplicates(seed, own), [("test_own", "test_one")])

    def test_copy_above_base_pair_reports_only_copy(self):
        base = ("def test_y():\n    assert g(3) == 4\n\n"
                "def test_z():\n    assert g(3) == 4\n")
        self.assertEqual(python_tests.new_duplicates(base, "def test_new():\n    assert g(3) == 4\n\n" + base),
                         [("test_new", "test_y")])

    def test_copy_inserted_above_single_base_test(self):
        # F-118: base has one test; the branch inserts an equal test above it. The member not on the base
        # is the copy, not the base test the old fallback named.
        body = "def test_a():\n    assert f(1) == 2\n"
        branch = "def test_new():\n    assert f(1) == 2\n\n" + body
        self.assertEqual(python_tests.new_duplicates(body, branch), [("test_new", "test_a")])

    def test_new_duplicates_are_sorted_by_test_name(self):
        base = "def test_a():\n    assert f(1)\n"
        branch = base + "\ndef test_z():\n    assert f(1)\n\ndef test_b():\n    assert f(1)\n"
        self.assertEqual(python_tests.new_duplicates(base, branch),
                         [("test_b", "test_a"), ("test_z", "test_a")])


class NewHidden(unittest.TestCase):
    def test_reports_new_hidden_tests_only(self):
        base = "def test_old():\n    pass\n\ndef helper():\n    def test_known():\n        pass\n"
        branch = base + "\nif __name__ == \"__main__\":\n    def test_c():\n        pass\n"
        self.assertEqual(python_tests.new_hidden(base, branch), [("test_c", 9)])

    def test_test_names_are_qualified(self):
        text = "def test_a():\n    pass\n\nclass T:\n    def test_b(self):\n        pass\n"
        self.assertEqual(python_tests.test_names(text), {"test_a", "T.test_b"})
