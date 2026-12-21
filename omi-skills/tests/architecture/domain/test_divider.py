"""divider.lines: section divider comments (rule 5)."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain import divider


class DividerLines(unittest.TestCase):
    def test_hash_dashes_with_word(self):
        # Catches: "# ---- gate ----" (omi_squad/pipeline.py) not flagged as a divider.
        self.assertEqual(divider.lines("# ---- gate ----"), [1])

    def test_slash_equals_with_word(self):
        # Catches: "// ===== merge" in JS not flagged.
        self.assertEqual(divider.lines("// ===== merge"), [1])

    def test_region(self):
        # Catches: "#region x" not flagged.
        self.assertEqual(divider.lines("#region x"), [1])

    def test_line_numbers(self):
        # Catches: wrong (0-based or off-by-one) line numbers in the sections rule.
        text = "x = 1\n# ---- gate ----\ny = 2\n// ===== merge\n"
        self.assertEqual(divider.lines(text), [2, 4])

    def test_short_or_wordless_runs_are_not_dividers(self):
        # Catches: "# ---" and trailing " # ---" with no word flagged.
        self.assertEqual(divider.lines("# -"), [])
        self.assertEqual(divider.lines("x = 1  # ---"), [])

    def test_encoding_cookie_is_not_a_divider(self):
        # Catches (fix-1 ruling): "# -*- coding: utf-8 -*-" flagged by [-=*]{3,}.
        self.assertEqual(divider.lines("# -*- coding: utf-8 -*-"), [])

    def test_dashes_inside_a_string_are_not_a_divider(self):
        # Catches: a "---" inside a string literal flagged as a comment divider.
        self.assertEqual(divider.lines('x = "---"'), [])
        self.assertEqual(divider.lines('s = "# ---- not a comment"'), [])


if __name__ == "__main__":
    unittest.main()
