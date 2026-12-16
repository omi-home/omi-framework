"""approve use case (moved from test_documents.py's direct approve cases)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.approve import approve
from omi_board.documents.use_cases.show_docs import get_doc
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"


class Approve(unittest.TestCase):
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

    def test_approve_syncs_and_sets_state(self):
        self.write(SPEC, "# Shop\n\nold line\n")
        approve(self.p, SPEC, by="alice")
        doc = get_doc(self.p, SPEC)
        self.assertEqual((doc["status"], doc["approved_number"], doc["approved_by"]), ("approved", 1, "alice"))
        self.assertTrue(doc["approved_at"])

    def test_approve_unknown_path_refused(self):
        with self.assertRaises(BoardError):
            approve(self.p, "docs/specs/none.md")


if __name__ == "__main__":
    unittest.main()
