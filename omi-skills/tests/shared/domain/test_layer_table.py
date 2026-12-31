"""layer_table: parsing the declared Go layers of one app."""
import unittest

import helpers  # noqa: F401
from omi_skills.shared.domain.config import ConfigError
from omi_skills.shared.domain.layer_table import LayerTable, describe, parse

WHERE = "apps[0]"
SPEC_RAW = {
    "stack": "go",
    "layers": {
        "internal/domain": [],
        "internal/app": ["internal/domain"],
        "internal/store": ["internal/app", "internal/domain"],
        "internal/api": ["internal/app", "internal/domain"],
    },
    "pure_layers": ["internal/domain", "internal/app"],
}


class LayerTableParse(unittest.TestCase):
    def test_spec_example(self):
        # Catches: the settings example from the spec not parsed as the table it shows.
        table = parse(SPEC_RAW, WHERE)
        self.assertIsInstance(table, LayerTable)
        self.assertEqual(table.imports, {
            "internal/domain": (),
            "internal/app": ("internal/domain",),
            "internal/store": ("internal/app", "internal/domain"),
            "internal/api": ("internal/app", "internal/domain"),
        })
        self.assertEqual(table.pure, ("internal/domain", "internal/app"))

    def test_folders_are_normalised(self):
        # Catches: `./internal/domain/` not read as `internal/domain`, backslashes kept.
        table = parse({
            "stack": "go",
            "layers": {"./internal/domain/": [], "internal\\app": ["./internal/domain/"]},
        }, WHERE)
        self.assertEqual(table.imports, {
            "internal/domain": (),
            "internal/app": ("internal/domain",),
        })
        self.assertEqual(table.pure, ())

    def test_folders_drop_empty_and_dot_parts(self):
        # Catches: `internal//domain`, `internal/./domain` and a trailing `/.` kept,
        # so the layer never matches a file (fix-1 F2).
        table = parse({
            "stack": "go",
            "layers": {
                "internal//domain": [],
                "internal/./app": ["internal//domain"],
                "internal/store/.": ["internal//app", "./internal/domain/."],
            },
            "pure_layers": ["internal/./domain"],
        }, WHERE)
        self.assertEqual(table.imports, {
            "internal/domain": (),
            "internal/app": ("internal/domain",),
            "internal/store": ("internal/app", "internal/domain"),
        })
        self.assertEqual(table.pure, ("internal/domain",))

    def test_no_layers_key_gives_none(self):
        self.assertIsNone(parse({"stack": "go"}, WHERE))
        self.assertIsNone(parse({"stack": "react"}, WHERE))

    def test_rejects_non_go_stack(self):
        for raw in ({"stack": "react", "layers": {"internal/domain": []}},
                    {"layers": {"internal/domain": []}}):
            with self.subTest(raw=raw), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                parse(raw, WHERE)

    def test_rejects_layers_not_an_object_or_empty(self):
        for layers in ([], "internal/domain", {}, None, 1):
            with self.subTest(layers=layers), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                parse({"stack": "go", "layers": layers}, WHERE)

    def test_accepts_folders_below_the_app(self):
        # Catches: a declared layer beside internal/ (contracts/, database/) refused.
        for key in ("contracts", "database", "internal/domain"):
            with self.subTest(key=key):
                table = parse({"stack": "go", "layers": {key: []}}, WHERE)
                self.assertEqual(table.imports, {key: ()})

    def test_refuses_cmd_as_the_entry(self):
        # Catches: cmd/ accepted as a layer, or refused with the old 'not below internal/' text.
        for key in ("cmd", "cmd/api"):
            with self.subTest(key=key):
                with self.assertRaises(ConfigError) as ctx:
                    parse({"stack": "go", "layers": {key: []}}, WHERE)
                self.assertEqual(str(ctx.exception), f"{WHERE}: layer '{key}' is the entry, not a layer")

    def test_refuses_folder_not_below_the_app(self):
        # Catches: an absolute key, '.' or '' accepted as a layer.
        for key in ("/internal/domain", ".", ""):
            with self.subTest(key=key):
                with self.assertRaises(ConfigError) as ctx:
                    parse({"stack": "go", "layers": {key: []}}, WHERE)
                self.assertEqual(str(ctx.exception), f"{WHERE}: layer '{key}' must be a folder below the app")

    def test_rejects_dotdot_part(self):
        # Catches: '..' escaping the app through a declared layer.
        for key in ("internal/../domain", "contracts/../x", "internal/a/../b"):
            with self.subTest(key=key):
                with self.assertRaises(ConfigError) as ctx:
                    parse({"stack": "go", "layers": {key: []}}, WHERE)
                self.assertEqual(str(ctx.exception), f"{WHERE}: layer '{key}' must not contain '..'")

    def test_rejects_duplicate_after_normalisation(self):
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
            parse({"stack": "go", "layers": {"internal/domain": [], "./internal/domain/": []}}, WHERE)
        # Catches: two keys collapsing to one folder when empty/dot parts drop (fix-1 F2).
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
            parse({"stack": "go", "layers": {"internal/domain": [], "internal//domain": []}}, WHERE)
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
            parse({"stack": "go", "layers": {"internal/./domain": [], "internal/domain/.": []}}, WHERE)

    def test_rejects_leading_slash(self):
        # Catches: a leading `/` dropped as an empty part, so `/internal/domain` is accepted.
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
            parse({"stack": "go", "layers": {"/internal/domain": []}}, WHERE)

    def test_rejects_value_not_a_list_of_strings(self):
        for value in ("internal/domain", [1], None, {"x": []}):
            with self.subTest(value=value), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                parse({"stack": "go", "layers": {"internal/domain": value}}, WHERE)

    def test_rejects_unknown_import(self):
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\].*internal/store"):
            parse({"stack": "go",
                   "layers": {"internal/domain": [], "internal/app": ["internal/store"]}}, WHERE)

    def test_rejects_unknown_pure_layer(self):
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\].*internal/store"):
            parse({"stack": "go", "layers": {"internal/domain": []},
                   "pure_layers": ["internal/store"]}, WHERE)

    def test_rejects_pure_layers_without_layers(self):
        with self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
            parse({"stack": "go", "pure_layers": ["internal/domain"]}, WHERE)

    def test_rejects_pure_layers_not_a_list_of_strings(self):
        for pure in ("internal/domain", [1], None):
            with self.subTest(pure=pure), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                parse({"stack": "go", "layers": {"internal/domain": []}, "pure_layers": pure}, WHERE)


class LayerTableDescribe(unittest.TestCase):
    def test_spec_example_exact_text(self):
        # Catches: the conventions not naming an app's layers, their order, imports or purity.
        self.assertEqual(describe("minibox/src/backend/services/identity", parse(SPEC_RAW, WHERE)), [
            "- `minibox/src/backend/services/identity`: laid out by layer; this replaces the feature layout "
            "there. `cmd/` may import every layer.",
            "  - `internal/domain`: imports no other layer; no I/O packages",
            "  - `internal/app`: may import `internal/domain`; no I/O packages",
            "  - `internal/store`: may import `internal/app`, `internal/domain`",
            "  - `internal/api`: may import `internal/app`, `internal/domain`",
        ])

    def test_non_pure_and_self_import_get_no_extra_words(self):
        # Catches: `; no I/O packages` on a non-pure layer, or a pure layer importing itself described as a second layer.
        table = LayerTable({"internal/domain": ("internal/domain",), "internal/store": ()}, ("internal/domain",))
        self.assertEqual(describe("api", table), [
            "- `api`: laid out by layer; this replaces the feature layout there. `cmd/` may import every layer.",
            "  - `internal/domain`: imports no other layer; no I/O packages",
            "  - `internal/store`: imports no other layer",
        ])


if __name__ == "__main__":
    unittest.main()
