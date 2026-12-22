"""js_imports.JsImports: (line, resolved path or bare specifier) per import."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.adapters.js_imports import JsImports
from omi_skills.architecture.ports import ImportReader

LIST = "web/items/components/list.js"


def imports(text, module=LIST):
    result = JsImports().imports(text, module)
    assert isinstance(result, list)
    return result


class JsImportsTest(unittest.TestCase):
    def test_io_calls_is_empty(self):
        # Catches: the regex reader inventing I/O calls for JavaScript.
        self.assertEqual(JsImports().io_calls("fs.readFileSync(x); a.exists()\n"), [])

    def test_protocol_methods_and_attribute_names_are_empty(self):
        # Catches: the port-use rule applying to JavaScript (Python only).
        self.assertEqual(JsImports().protocol_methods("class R { find() {} }\n"), [])
        self.assertEqual(JsImports().attribute_names("p.items.get_item(k)\n"), set())

    def test_definitions_is_empty_for_js(self):
        # Catches: the wrapper rule applying to JavaScript (Python only).
        self.assertEqual(JsImports().definitions("function f() {}\nclass A {}\n"), [])

    def test_implements_import_reader(self):
        # Catches: JsImports drifting from the ports.ImportReader surface.
        self.assertIsInstance(JsImports(), ImportReader)

    def test_specifiers_are_given_as_written(self):
        # Catches: specifiers resolved or reordered before the caller sees them.
        text = 'import a from "../x.js"\nimport("@/y");\nimport "z"\n'
        self.assertEqual(sorted(JsImports().specifiers(text)), [(1, "../x.js"), (2, "@/y"), (3, "z")])

    def test_import_from_resolved_against_the_file_folder(self):
        # Catches: `../model/item.js` left relative, so place_of cannot place it.
        self.assertEqual(imports('import { a } from "../model/item.js"\n'),
                         [(1, "web/items/model/item")])

    def test_export_star_from_is_found(self):
        # Catches: re-exported modules escaping the layers check.
        self.assertEqual(imports('export * from "./x.js"\n'),
                         [(1, "web/items/components/x")])

    def test_bare_import_is_returned_as_is(self):
        # Catches: bare package specifiers resolved away or dropped.
        self.assertEqual(imports('import "x"\n'), [(1, "x")])

    def test_import_line_is_its_own_line_without_semicolons(self):
        # Catches (F2): an earlier `export` capturing a later `from` across lines.
        text = 'export function f() {\n  return 1\n}\nimport { z } from "./z.js"\n'
        self.assertEqual(imports(text), [(4, "web/items/components/z")])

    def test_dynamic_import_is_found(self):
        # Catches: `import("…")` missing while static imports are caught.
        self.assertEqual(imports('const m = await import("./y.js")\n'),
                         [(1, "web/items/components/y")])


if __name__ == "__main__":
    unittest.main()
