"""diff use case (moved from test_documents.py's direct diff case)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.diff import diff
from omi_board.documents.use_cases.sync import sync
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"


class Diff(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        self.conn = open_board(self.root)
        self.p = documents_ports(self.conn, self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_diff_without_approval_is_from_empty_and_explicit_range(self):
        self.write(SPEC, "# Shop\n")
        sync(self.p)
        self.assertIn("+# Shop", diff(self.p, SPEC))
        self.write(SPEC, "# Shop\nx\n")
        sync(self.p)
        self.assertEqual(diff(self.p, SPEC, 1, 2).count("+x"), 1)
        with self.assertRaises(BoardError):
            diff(self.p, SPEC, 1, 9)


if __name__ == "__main__":
    unittest.main()
