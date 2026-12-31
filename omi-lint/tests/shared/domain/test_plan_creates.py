"""parse_creates: read the `Create:` lines of a plan's Files blocks."""
import unittest

from omi_lint.shared.domain.plan_creates import parse_creates

PLAN = "# Plan\n\n### Task 2: Alpha\n\n**Files:**\n"


class ParseCreatesTests(unittest.TestCase):
    def test_no_test_note_marks_every_path_of_the_bullet(self):
        # Catches: a `(no test: reason)` note dropped or applied to only one path of a bullet.
        text = PLAN + "- Create: `a/x.go`, `a/y.go` (no test: glue)\n"
        self.assertEqual(parse_creates(text), [(2, "a/x.go", True), (2, "a/y.go", True)])

    def test_bullet_inside_a_fenced_block_is_not_read(self):
        # Catches: an example Create: inside a code fence treated as a created file.
        text = PLAN + "```\n- Create: `a/x.go`\n```\n"
        self.assertEqual(parse_creates(text), [])

    def test_modify_bullet_is_not_read(self):
        # Catches: a Modify: path reported as created.
        text = PLAN + "- Modify: `a/x.go`\n"
        self.assertEqual(parse_creates(text), [])

    def test_line_suffix_is_dropped(self):
        # Catches: a `:12,40` line suffix kept on the created path.
        text = PLAN + "- Create: `a/x.go:12,40`\n"
        self.assertEqual(parse_creates(text), [(2, "a/x.go", False)])


if __name__ == "__main__":
    unittest.main()
