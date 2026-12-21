"""markers: what counts as a shortcut comment and how a hit becomes a row."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.debt.domain.markers import pattern, row  # noqa: E402


class Markers(unittest.TestCase):
    def test_marker_after_comment_token(self):
        # Catches: a real `# shortcut:` comment not recognised, or its ceiling and upgrade split wrongly.
        text = "x = 1  # shortcut: 100 rows, paginate"
        r = row("a.py", 3, text, pattern("shortcut"))
        self.assertEqual(r, {"path": "a.py", "line": 3, "ceiling": "100 rows", "upgrade": "paginate",
                             "no_trigger": False})

    def test_marker_in_plain_text_is_ignored(self):
        # Catches: prose or a string holding the word counted as debt.
        self.assertIsNone(row("a.py", 1, "label = 'shortcut: Ctrl+S'", pattern("shortcut")))
        self.assertIsNone(row("a.py", 1, 'flag = "--shortcut: no"', pattern("shortcut")))


if __name__ == "__main__":
    unittest.main()
