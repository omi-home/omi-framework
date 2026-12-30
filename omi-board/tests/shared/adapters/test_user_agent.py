"""omi_board.shared.adapters.user_agent: the User-Agent the board's HTTP reads send."""
import json
import unittest

from helpers import PLUGIN
from omi_board.shared.adapters.user_agent import user_agent


class UserAgent(unittest.TestCase):
    def test_names_the_board_and_its_version(self):
        # Catches: the plugin.json path breaking after the move, or urllib's refused default agent coming back.
        version = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(user_agent(), f"omi-board/{version}")


if __name__ == "__main__":
    unittest.main()
