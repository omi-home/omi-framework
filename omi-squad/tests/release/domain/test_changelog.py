"""changelog: release notes grouped by Conventional Commit type."""
import unittest

from omi_squad.release.domain.changelog import changelog


class Changelog(unittest.TestCase):
    def test_changelog_groups(self):
        text = changelog("v0.2.0", ["feat(api): orders list", "fix: crash on empty", "chore: deps",
                                    "chore(release): v0.1.0"], "2026-12-05")
        self.assertEqual(text, "## v0.2.0 (2026-12-05)\n\n### Features\n\n- orders list\n\n### Fixes\n\n"
                               "- crash on empty\n\n### Other\n\n- deps\n")


if __name__ == "__main__":
    unittest.main()
