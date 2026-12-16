"""plans.domain.callers: functions a file defines, and production sources that call one of them."""
import unittest

from omi_board.plans.domain.callers import callers, calls, definitions


class Definitions(unittest.TestCase):
    def test_top_level_functions_async_and_methods(self):
        text = ("def f():\n    pass\n\n"
                "async def g():\n    pass\n\n"
                "class C:\n    def m(self):\n        pass\n\n"
                "def outer():\n    def inner():\n        pass\n"
                "x = 1\n")
        self.assertEqual(definitions(text), {"f", "g", "m", "outer"})

    def test_syntax_error_defines_nothing(self):
        self.assertEqual(definitions("def f(:\n"), set())


class Calls(unittest.TestCase):
    def test_bare_and_attribute_calls(self):
        self.assertTrue(calls("f()\n", "f"))
        self.assertTrue(calls("obj.f(1)\n", "f"))
        self.assertTrue(calls("self.f()\n", "f"))

    def test_definition_or_reference_is_not_a_call(self):
        self.assertFalse(calls("def f():\n    pass\n", "f"))
        self.assertFalse(calls("x = f\n", "f"))
        self.assertFalse(calls("g()\n", "f"))
        self.assertFalse(calls("def f(:\n", "f"))


class Callers(unittest.TestCase):
    def test_only_importers_that_call(self):
        sources = {
            "pkg/mod.py": "def f():\n    return 1\n",
            "pkg/user.py": "from pkg.mod import f\nf()\n",
            "pkg/attr.py": "import pkg.mod\npkg.mod.f()\n",
            "pkg/other.py": "from pkg.mod import g\ng()\n",
            "pkg/stranger.py": "f()\n",
        }
        self.assertEqual(callers("pkg/mod.py", sources, "f"),
                         ["pkg/attr.py", "pkg/user.py"])

    def test_defining_file_itself_is_not_a_caller(self):
        sources = {"pkg/mod.py": "def f():\n    return f()\n"}
        self.assertEqual(callers("pkg/mod.py", sources, "f"), [])


if __name__ == "__main__":
    unittest.main()
