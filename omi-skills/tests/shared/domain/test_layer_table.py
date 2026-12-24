"""layer_table: parsing the declared Go layers of one app."""
import unittest

import helpers  # noqa: F401
from omi_skills.shared.domain.config import ConfigError
from omi_skills.shared.domain.layer_table import LayerTable, parse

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

    def test_rejects_key_outside_internal(self):
        for key in ("cmd/api", "domain", "pkg/domain", "internal", ""):
            with self.subTest(key=key), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                try:
                    parse({"stack": "go", "layers": {key: []}}, WHERE)
                except ConfigError as e:
                    self.assertIn(repr(key) if key else "''", str(e))
                    raise

    def test_rejects_dotdot_part(self):
        for key in ("internal/../domain", "internal/a/../b"):
            with self.subTest(key=key), self.assertRaisesRegex(ConfigError, r"^apps\[0\]"):
                parse({"stack": "go", "layers": {key: []}}, WHERE)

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


if __name__ == "__main__":
    unittest.main()
