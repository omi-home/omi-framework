"""python_imports.PythonImports: (line, absolute dotted module) per import."""
import unittest

import helpers  # noqa: F401

from omi_check.architecture.adapters.python_imports import PythonImports
from omi_check.architecture.ports import ImportReader

MODULE = "omi_squad.pipeline.use_cases.gate"


def imports(text, module=MODULE):
    result = PythonImports().imports(text, module)
    assert isinstance(result, list)
    return result


class PythonImportsTest(unittest.TestCase):
    def test_implements_import_reader(self):
        # Catches: PythonImports drifting from the ports.ImportReader surface.
        self.assertIsInstance(PythonImports(), ImportReader)

    def test_import_dotted_name(self):
        # Catches: `import os.path` mangled to `os` (I/O check would miss subpath attribution).
        self.assertEqual(imports("import os.path\n"), [(1, "os.path")])

    def test_from_import_gives_parent_module(self):
        # Catches: `from os import path` read as `os.path` or `path`.
        self.assertEqual(imports("from os import path\n"), [(1, "os")])

    def test_from_import_relative_two_levels(self):
        # Catches: `from ..domain import findings` unresolved or only one of base/member kept.
        self.assertEqual(
            imports("from ..domain import findings\n"),
            [(1, "omi_squad.pipeline.domain"), (1, "omi_squad.pipeline.domain.findings")])

    def test_from_import_relative_one_dot(self):
        # Catches: `from . import ports` resolved against the file's own package.
        self.assertEqual(imports("from . import ports\n"),
                         [(1, "omi_squad.pipeline.use_cases.ports")])

    def test_import_inside_function_is_found_with_its_line(self):
        # Catches: top-level-only walking missing a nested I/O import.
        self.assertEqual(imports("def f():\n    import subprocess\n"),
                         [(2, "subprocess")])

    def test_syntax_error_returns_empty(self):
        # Catches: a broken file crashing the architecture check instead of yielding [].
        self.assertEqual(imports("def broken(:\n"), [])


if __name__ == "__main__":
    unittest.main()
