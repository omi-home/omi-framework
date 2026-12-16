"""omi_board.shared.domain.harnesses: the harness catalog."""
import unittest

from omi_board.shared.domain.harnesses import HARNESSES, describe


class Harnesses(unittest.TestCase):
    def test_claudecode_compat(self):
        d = describe()["claudecode"]
        self.assertEqual(d["accounts"], ["api:anthropic-messages", "claude-subscription"])
        self.assertNotIn("models", d)

    def test_opencode_harness(self):
        h = HARNESSES["opencode"]
        self.assertEqual(h.ACCOUNTS, frozenset({"api:openai-chat"}))


if __name__ == "__main__":
    unittest.main()
