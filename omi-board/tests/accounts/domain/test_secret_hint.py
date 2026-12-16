"""omi_board.accounts.domain.secret_hint: a hint never shows more than the last 4 characters."""
import unittest

from omi_board.accounts.domain.secret_hint import hint


class SecretHint(unittest.TestCase):
    def test_hint(self):
        self.assertEqual(hint("sk-abc12345"), "...2345")
        self.assertEqual(hint("abcdefgh"), "...efgh")
        self.assertEqual(hint("short"), "...")


if __name__ == "__main__":
    unittest.main()
