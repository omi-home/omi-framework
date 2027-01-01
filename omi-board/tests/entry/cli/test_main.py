"""entry/cli/main.py: every top-level command of the old flat cli.py is still registered."""
import unittest

from omi_board.entry.cli.main import build_parser

TOP_LEVEL = ["backup", "web", "files", "add", "template", "show", "list", "edit", "move", "delete", "plan-review", "assign",
             "history", "label", "link", "depend", "hand-over", "milestone", "import-plan", "files-check",
             "lock", "unlock", "locks", "queue", "live", "agent-run", "finding", "field-feedback", "feedback",
             "doc", "squad-config"]


class Main(unittest.TestCase):
    def test_every_command_is_registered(self):
        # Catches: a command group dropped or renamed while splitting cli.py per command group.
        parser = build_parser()
        sub = parser._subparsers._group_actions[0]
        self.assertEqual(list(sub.choices), TOP_LEVEL)


if __name__ == "__main__":
    unittest.main()
