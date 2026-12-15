"""supersede use case (moved from test_documents.py's direct supersede case)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.show_docs import get_doc
from omi_board.documents.use_cases.supersede import supersede
from omi_board.documents.use_cases.sync import sync
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board

SPEC = "docs/specs/shop.md"


class Supersede(unittest.TestCase):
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

    def test_supersede_sets_both_rows(self):
        self.write(SPEC, "# Shop\n")
        self.write("docs/specs/shop2.md", "# Shop 2\n")
        sync(self.p)
        supersede(self.p, SPEC, "docs/specs/shop2.md")
        old = get_doc(self.p, SPEC)
        self.assertEqual((old["status"], old["superseded_by"]), ("superseded", "docs/specs/shop2.md"))
        self.assertEqual(get_doc(self.p, "docs/specs/shop2.md")["status"], "draft")


if __name__ == "__main__":
    unittest.main()
