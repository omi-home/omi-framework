"""omi_board.secret_box: DPAPI on Windows, plain UTF-8 elsewhere; hints never show more than the last 4."""
import sys
import unittest

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_board import secret_box
from omi_board.shared.domain.errors import BoardError

WINDOWS = sys.platform == "win32"


class SecretBoxTest(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(secret_box.open_(secret_box.seal("sk-abc12345")), "sk-abc12345")

    @unittest.skipUnless(WINDOWS, "DPAPI only on Windows")
    def test_sealed_blob_hides_plaintext(self):
        self.assertNotIn(b"sk-abc12345", secret_box.seal("sk-abc12345"))

    @unittest.skipUnless(WINDOWS, "DPAPI only on Windows")
    def test_garbage_is_refused(self):
        with self.assertRaises(BoardError):
            secret_box.open_(b"garbage")

    def test_hint(self):
        self.assertEqual(secret_box.hint("sk-abc12345"), "...2345")
        self.assertEqual(secret_box.hint("abcdefgh"), "...efgh")
        self.assertEqual(secret_box.hint("short"), "...")


if __name__ == "__main__":
    unittest.main()
