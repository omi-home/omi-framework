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

    def test_from_import_gives_parent_and_member_modules(self):
        # Catches: `from os import path` read as only `os` (review F3 ruling: base + member).
        self.assertEqual(imports("from os import path\n"), [(1, "os"), (1, "os.path")])

    def test_from_import_multiple_members(self):
        # Catches: `from X import a, b` missing X.b, so a layer rule never sees it.
        self.assertEqual(
            imports("from omi_squad.pipeline import adapters, domain\n"),
            [(1, "omi_squad.pipeline"), (1, "omi_squad.pipeline.adapters"),
             (1, "omi_squad.pipeline.domain")])

    def test_from_import_relative_in_package_init(self):
        # Catches (F4 ruling): module `pkg.__init__` — one dot is the package itself.
        self.assertEqual(imports("from . import ports\n", "omi_squad.pipeline.__init__"),
                         [(1, "omi_squad.pipeline.ports")])
        self.assertEqual(imports("from ..domain import findings\n", "omi_squad.pipeline.use_cases.__init__"),
                         [(1, "omi_squad.pipeline.domain"), (1, "omi_squad.pipeline.domain.findings")])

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

    def test_nul_byte_returns_empty(self):
        # Catches (F1): ast.parse raises ValueError (not SyntaxError) on Python 3.11 for NUL bytes.
        self.assertEqual(imports("x = 1\x00"), [])


if __name__ == "__main__":
    unittest.main()
