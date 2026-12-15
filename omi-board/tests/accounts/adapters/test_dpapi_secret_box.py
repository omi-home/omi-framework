"""omi_board.accounts.adapters.dpapi_secret_box: DPAPI on Windows, plain UTF-8 elsewhere."""
import sys
import unittest

from omi_board.accounts.adapters.dpapi_secret_box import DpapiSecretBox
from omi_board.shared.domain.errors import BoardError

WINDOWS = sys.platform == "win32"


class SecretBoxTest(unittest.TestCase):
    def test_round_trip(self):
        box = DpapiSecretBox()
        self.assertEqual(box.open_(box.seal("sk-abc12345")), "sk-abc12345")

    @unittest.skipUnless(WINDOWS, "DPAPI only on Windows")
    def test_sealed_blob_hides_plaintext(self):
        self.assertNotIn(b"sk-abc12345", DpapiSecretBox().seal("sk-abc12345"))

    @unittest.skipUnless(WINDOWS, "DPAPI only on Windows")
    def test_garbage_is_refused(self):
        with self.assertRaises(BoardError):
            DpapiSecretBox().open_(b"garbage")

    @unittest.skipIf(WINDOWS, "plain text only off Windows")
    def test_undecodable_blob_is_refused_without_its_bytes(self):
        with self.assertRaises(BoardError) as caught:
            DpapiSecretBox().open_(b"\xff\xfe")
        self.assertEqual(str(caught.exception), "secret cannot be decoded")


if __name__ == "__main__":
    unittest.main()
