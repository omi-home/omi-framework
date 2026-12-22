"""Issue blocks: framework-issues.md split at `# ` titles outside code fences, and joined back unchanged."""
import unittest

import helpers  # noqa: F401
from omi_squad.agents.domain.issue_blocks import split_blocks, join_blocks

TEXT = ("# omi-squad: gate ignores verify paths\n\n## What happened\n\nIt ran nothing.\n\n"
        "# gap: omi-skills: no step for X\n\n## What happened\n\n```\n# not a title\n```\n\nNone.\n")


class IssueBlocks(unittest.TestCase):
    def test_two_blocks_with_kinds_and_titles(self):
        blocks = split_blocks(TEXT)
        self.assertEqual([(b.kind, b.title) for b in blocks],
                         [("bug", "omi-squad: gate ignores verify paths"), ("change", "omi-skills: no step for X")])
        self.assertEqual(blocks[0].body, "\n## What happened\n\nIt ran nothing.\n\n")

    def test_title_inside_a_fence_does_not_split(self):
        # Catches: a shell comment in a code block cutting a report in two.
        blocks = split_blocks(TEXT)
        self.assertIn("# not a title", blocks[1].body)
        self.assertEqual(len(blocks), 2)

    def test_text_before_the_first_title_is_a_block_without_title(self):
        blocks = split_blocks("stray note\n" + TEXT)
        self.assertEqual((blocks[0].kind, blocks[0].title, blocks[0].raw), ("bug", "", "stray note\n"))
        self.assertEqual(len(blocks), 3)

    def test_join_gives_the_text_back(self):
        for text in (TEXT, "stray\n" + TEXT, "", "# a: b"):
            with self.subTest(text=text):
                self.assertEqual(join_blocks(split_blocks(text)), text)


if __name__ == "__main__":
    unittest.main()
