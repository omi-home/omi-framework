"""entry/cli/args.py: the moved argument helpers keep today's behaviour."""
import unittest

from omi_board.entry.cli.args import _file_arg, _nullable
from omi_board.entry.cli.main import build_parser
from omi_board.entry.cli.profile_commands import _cmd_sc_pick
from omi_board.shared.domain.errors import BoardError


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

    def test_pick_exclude_repeats(self):
        # Catches: `--exclude` keeping only its last value, so a second skipped profile is picked again (OMI-425).
        args = build_parser().parse_args(["squad-config", "pick", "--role", "engineer", "--level", "medium",
                                          "--exclude", "a", "--exclude", "b"])
        self.assertEqual(args.exclude, ["a", "b"])

    def test_pick_exclude_needs_role_and_level(self):
        # Catches: `--exclude` silently ignored on a forced profile pick.
        args = build_parser().parse_args(["squad-config", "pick", "a", "--exclude", "b"])
        with self.assertRaisesRegex(BoardError, "pick takes a profile name, or --role and --level"):
            _cmd_sc_pick(args, None, None)


if __name__ == "__main__":
    unittest.main()
