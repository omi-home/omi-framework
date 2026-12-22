"""entry/cli/profile_commands.py: `squad-config pick` arguments and their refusals."""
import unittest

from omi_board.entry.cli.main import build_parser
from omi_board.entry.cli.profile_commands import _cmd_sc_pick
from omi_board.shared.domain.errors import BoardError


class PickArgs(unittest.TestCase):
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
