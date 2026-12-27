"""scope: the changed paths outside a task's files."""
import unittest

import helpers  # noqa: F401
from omi_lint.change.domain.scope import split_scope


class SplitScope(unittest.TestCase):
    def test_split_scope(self):
        outside, auto = split_scope(["p/a.py", "p/tests/test_a.py", "q/b.py", "p/web/x.js"],
                                    ("p/a.py", "p/web/"), ("p/tests/", "p/README.md"))
        self.assertEqual((outside, auto), (["q/b.py"], ["p/tests/test_a.py"]))

    def test_file_entry_covers_only_itself_and_files_win_over_auto(self):
        # Catches: a file entry read as a prefix, or a listed file also reported as automatic.
        self.assertEqual(split_scope(["p/a.pyc", "p/a.py"], ("p/a.py",), ("p/",)), ([], ["p/a.pyc"]))
        self.assertEqual(split_scope(["p/a.pyc"], ("p/a.py",), ()), (["p/a.pyc"], []))
