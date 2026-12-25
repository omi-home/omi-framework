"""The rebase-conflict text for the engineer: the paths, develop's new commits, what to do (pure)."""
import unittest

import helpers  # noqa: F401
from omi_squad.pipeline.domain.rebase_conflict import conflict_text


class ConflictText(unittest.TestCase):
    def test_text_names_each_path_the_log_and_the_branch(self):
        # Catches: the engineer told to resolve a rebase conflict without where, what landed meanwhile, or on what.
        text = conflict_text("OMI-2", "develop", ["a.go", "shared.go"],
                             "abc1234 feat: elsewhere\ndef5678 feat: other")
        self.assertEqual(text,
                         "Rebasing your branch on the latest develop conflicts in:\n"
                         "- a.go\n"
                         "- shared.go\n"
                         "\n"
                         "New commits on develop since your branch started:\n"
                         "```\n"
                         "abc1234 feat: elsewhere\ndef5678 feat: other\n"
                         "```\n"
                         "\n"
                         "Fetch, rebase task/OMI-2 on origin/develop, resolve the conflicts and commit.")

    def test_empty_log_reads_see_git_log(self):
        # Catches: an empty log (the branch-start commit unknown here) leaving a blank code block to act on.
        text = conflict_text("OMI-2", "develop", ["a.go"], "")
        self.assertIn("(see git log)", text)
        self.assertIn("rebase task/OMI-2 on origin/develop", text)


if __name__ == "__main__":
    unittest.main()
