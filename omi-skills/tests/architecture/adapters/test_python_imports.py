"""python_imports.PythonImports: (line, absolute dotted module) per import."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.adapters.python_imports import PythonImports
from omi_skills.architecture.ports import ImportReader

MODULE = "omi_squad.pipeline.use_cases.gate"


def imports(text, module=MODULE):
    result = PythonImports().imports(text, module)
    assert isinstance(result, list)
    return result


class PythonImportsTest(unittest.TestCase):
    def test_implements_import_reader(self):
        # Catches: PythonImports drifting from the ports.ImportReader surface.
        self.assertIsInstance(PythonImports(), ImportReader)

    def test_definitions_lists_top_level_defs_and_classes(self):
        # Catches: nested methods listed, or a class/def missed.
        text = "import sys\ndef main():\n    pass\nclass A:\n    def m(self): pass\n"
        self.assertEqual(PythonImports().definitions(text), [(2, "main"), (4, "A")])

    def test_definitions_on_syntax_error_is_empty(self):
        # Catches: a broken script crashing the wrapper rule.
        self.assertEqual(PythonImports().definitions("def (:\n"), [])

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


def io_calls(text):
    return [(c.line, c.name, c.receiver_is_port) for c in PythonImports().io_calls(text)]


class PythonIoCallsTest(unittest.TestCase):
    def test_path_method_calls(self):
        # Catches: Path(x).read_text() and (folder / "a").write_text() not seen.
        text = "def f(x, folder, t):\n    Path(x).read_text()\n    (folder / 'a').write_text(t)\n"
        self.assertEqual(io_calls(text), [(2, "read_text", False), (3, "write_text", False)])

    def test_builtin_open_only_when_not_shadowed(self):
        # Catches: open() missed, or a module's own open() flagged.
        self.assertEqual(io_calls("open(f)\n"), [(1, "open", False)])
        self.assertEqual(io_calls("def open(f): ...\nopen(f)\n"), [])
        self.assertEqual(io_calls("from x import open\nopen(f)\n"), [])
        self.assertEqual(io_calls("open = 1\nopen(f)\n"), [])

    def test_port_receivers(self):
        # Catches: calls through a ports-typed parameter flagged.
        text = ("from ..ports import Ports, FileSource\n"
                "def f(p: Ports, files: FileSource, q: Other):\n"
                "    p.files.exists(x)\n    files.exists(x)\n    q.exists(x)\n    files.open(x)\n")
        self.assertEqual(io_calls(text), [(3, "exists", True), (4, "exists", True), (5, "exists", False),
                                          (6, "open", True)])

    def test_port_via_from_import_ports_module(self):
        # Catches: `from . import ports` / `p: ports.Ports` branch missed.
        text = ("from . import ports\n"
                "def f(p: ports.Ports, x):\n"
                "    p.files.exists(x)\n    p.open(x)\n")
        self.assertEqual(io_calls(text), [(3, "exists", True), (4, "open", True)])

    def test_from_pathlib_does_not_emit_bare_pathlib(self):
        # Catches: `from pathlib import PurePosixPath` making bare pathlib look like I/O.
        self.assertEqual(imports("from pathlib import PurePosixPath\n"), [(1, "pathlib.PurePosixPath")])
        self.assertEqual(imports("from pathlib import Path\n"), [(1, "pathlib.Path")])
        self.assertEqual(imports("import pathlib\n"), [(1, "pathlib")])
        self.assertEqual(imports("from pathlib import Path, PurePath\n"),
                         [(1, "pathlib.Path"), (1, "pathlib.PurePath")])
        # F-108: a star import emits the bare base too (nothing else names it).
        self.assertEqual(imports("from pathlib import *\n"), [(1, "pathlib")])

    def test_annotation_not_from_ports_is_not_a_port(self):
        # Catches: any annotation counting as a port.
        text = "from .model import Ports\ndef f(p: Ports):\n    p.exists(x)\n"
        self.assertEqual(io_calls(text), [(3, "exists", False)])

    def test_names_outside_the_set_are_ignored(self):
        # Catches: str.replace, datetime.replace, re groups flagged.
        text = "a = 'a-b'.replace('-', '_')\nnow.replace(hour=1)\nre.match(x, y).group(1)\n"
        self.assertEqual(io_calls(text), [])

    def test_syntax_error_is_empty(self):
        # Catches: a broken file crashing the check.
        self.assertEqual(io_calls("def (:\n"), [])


class ProtocolMethodsTest(unittest.TestCase):
    def test_protocol_methods_found(self):
        # Catches: methods of a Protocol class not read (the unused-port rule misses them).
        text = ("from typing import Protocol\n"
                "class R(Protocol):\n"
                "    def find(self, k): ...\n"
                "    def save(self, x): ...\n")
        self.assertEqual(PythonImports().protocol_methods(text), [(3, "R", "find"), (4, "R", "save")])

    def test_typing_protocol_qualified(self):
        # Catches: `class R(typing.Protocol)` bases missed.
        text = "import typing\nclass R(typing.Protocol):\n    def find(self, k): ...\n"
        self.assertEqual(PythonImports().protocol_methods(text), [(3, "R", "find")])

    def test_generic_protocol_base(self):
        # Catches (F-113): `class R(Protocol[T])` skipped because its base is a Subscript.
        text = ("from typing import Protocol, TypeVar\n"
                "T = TypeVar('T')\n"
                "class R(Protocol[T]):\n"
                "    def find(self, k): ...\n")
        self.assertEqual(PythonImports().protocol_methods(text), [(4, "R", "find")])

    def test_plain_class_and_dataclass_yield_nothing(self):
        # Catches: ordinary classes (not ports) treated as Protocol carriers.
        self.assertEqual(PythonImports().protocol_methods("class R:\n    def find(self): ...\n"), [])
        text = "from dataclasses import dataclass\n@dataclass\nclass R:\n    def find(self): ...\n"
        self.assertEqual(PythonImports().protocol_methods(text), [])

    def test_syntax_error_is_empty(self):
        # Catches: a broken file crashing the check.
        self.assertEqual(PythonImports().protocol_methods("class R(Protocol:\n"), [])


class AttributeNamesTest(unittest.TestCase):
    def test_attribute_names_of_chain(self):
        # Catches: `p.items.get_item(k)` names lost, so a used port method looks unused.
        self.assertEqual(PythonImports().attribute_names("p.items.get_item(k)\n"),
                         {"items", "get_item"})

    def test_syntax_error_is_empty(self):
        # Catches: a broken file crashing the check.
        self.assertEqual(PythonImports().attribute_names("def (:\n"), set())


if __name__ == "__main__":
    unittest.main()
