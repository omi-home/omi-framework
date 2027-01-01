"""entry/cli/profile_commands.py: `squad-config pick` arguments and their refusals."""
import tempfile
import unittest

from helpers import make_root

from omi_board.entry.cli.main import build_parser
from omi_board.entry.cli.profile_commands import _cmd_sc_pick
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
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


class ProfileOffHours(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def run_cmd(self, *argv):
        args = build_parser().parse_args(["--root", str(self.root), *argv])
        with transaction(self.conn):
            return args.run(args, self.conn, self.root)

    def test_add_and_edit_offer_off_hours_help(self):
        # Catches: --off-hours missing from add or edit, or help without the required example.
        squad = build_parser()._subparsers._group_actions[0].choices["squad-config"]
        profile = squad._subparsers._group_actions[0].choices["profile"]
        actions = profile._subparsers._group_actions[0].choices
        help_text = 'local hours in which new work goes to another profile, e.g. "mon-fri 08:00-11:00,13:00-17:00" (\'none\' clears)'
        for verb in ("add", "edit"):
            flags = {o for a in actions[verb]._actions for o in a.option_strings}
            self.assertIn("--off-hours", flags)
            self.assertEqual(next(a.help for a in actions[verb]._actions if "--off-hours" in a.option_strings),
                             help_text)

    def test_add_and_edit_pass_off_hours_through(self):
        # Catches: the CLI accepting --off-hours but silently dropping it on add or edit.
        p, line = self.run_cmd("squad-config", "profile", "add", "p", "--role", "engineer", "--model", "sonnet",
                               "--effort", "low", "--off-hours", "sat 9:00-10:00")
        self.assertEqual(p["off_hours"], "sat 09:00-10:00")
        self.assertTrue(line.endswith("  off hours sat 09:00-10:00"), line)
        p, line = self.run_cmd("squad-config", "profile", "edit", "p", "--off-hours",
                               "mon-fri 08:00-11:00,13:00-17:00")
        self.assertEqual(p["off_hours"], "mon-fri 08:00-11:00,13:00-17:00")
        self.assertTrue(line.endswith("  off hours mon-fri 08:00-11:00,13:00-17:00"), line)
        p, line = self.run_cmd("squad-config", "profile", "edit", "p", "--off-hours", "none")
        self.assertIsNone(p["off_hours"])
        self.assertNotIn("off hours", line)

    def test_edit_rejects_bad_off_hours(self):
        # Catches: a bad range reaching the board or being accepted without the format example.
        with self.assertRaises(BoardError) as raised:
            self.run_cmd("squad-config", "profile", "edit", "engineer", "--off-hours", "mon-fri 11:00-08:00")
        self.assertIn("must end after it starts", str(raised.exception))
        self.assertIn('mon-fri 08:00-11:00,13:00-17:00', str(raised.exception))


if __name__ == "__main__":
    unittest.main()
