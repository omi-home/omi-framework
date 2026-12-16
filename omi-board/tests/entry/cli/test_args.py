"""entry/cli/args.py: the moved argument helpers keep today's behaviour."""
import unittest

from omi_board.entry.cli.args import _file_arg, _nullable


class Args(unittest.TestCase):
    def test_nullable_clears_none_words(self):
        # Catches: `--risk none` stopping clearing a nullable field after the move.
        self.assertIsNone(_nullable("NONE"))
        self.assertIsNone(_nullable(""))
        self.assertEqual(_nullable("high"), "high")
        self.assertIsNone(_nullable(None))

    def test_file_arg_splits_action_and_path(self):
        # Catches: `edit --file modify:a.py` mis-parsing after the move.
        self.assertEqual(_file_arg("modify:a.py"), ("modify", "a.py"))
        self.assertEqual(_file_arg("none"), ("none", None))


if __name__ == "__main__":
    unittest.main()
