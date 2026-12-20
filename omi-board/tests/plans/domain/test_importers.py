"""plans.domain.importers: source files that import a module, or a named symbol from it."""
import unittest

from omi_board.plans.domain.importers import importers


class Importers(unittest.TestCase):
    def test_finds_module_and_name_importers(self):
        sources = {
            "a.py": "import pkg.mod as m\n",
            "b.py": "from pkg.mod import thing\n",
            "c.py": "from pkg import mod\n",
            "d.py": "import pkg.other\n",
            "e.py": "import pkg.mod.sub\n",
            "f.py": "from pkg.mod import other as o\n",
        }
        self.assertEqual(importers("pkg/mod.py", sources),
                         ["a.py", "b.py", "c.py", "e.py", "f.py"])
        self.assertEqual(importers("pkg/mod.py", sources, name="thing"), ["b.py"])
        self.assertEqual(importers("pkg/mod.py", sources, name="missing"), [])

    def test_ignores_the_module_itself_and_relative_imports_of_a_package(self):
        sources = {"pkg/mod.py": "import pkg.mod\n", "pkg/x.py": "from . import mod\n",
                   "pkg/y.py": "from .mod import thing\n"}
        # pkg/x.py imports pkg.mod as a package member; pkg/y.py relatively imports the name.
        self.assertEqual(importers("pkg/mod.py", sources, name="thing"), ["pkg/y.py"])


if __name__ == "__main__":
    unittest.main()
