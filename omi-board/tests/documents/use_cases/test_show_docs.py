"""show_docs use case: get_doc, list_docs, version_content (moved from test_documents.py)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.show_docs import get_doc, list_docs, version_content
from omi_board.documents.use_cases.sync import sync
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"


class ShowDocs(unittest.TestCase):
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

    def test_list_filters_and_unknown_ref(self):
        self.write(SPEC, "# Shop\n")
        self.write("docs/plans/p.md", "# P\n")
        sync(self.p)
        self.assertEqual([d["path"] for d in list_docs(self.p, kind="spec")], [SPEC])
        self.assertEqual(list_docs(self.p, status="approved"), [])
        with self.assertRaises(BoardError):
            get_doc(self.p, "docs/specs/none.md")

    def test_version_content_by_number_and_id(self):
        self.write(SPEC, "# Shop\n\nold line\n")
        sync(self.p)
        self.write(SPEC, "# Shop\n\nnew line\n")
        sync(self.p)
        self.assertIn("old line", version_content(self.p, SPEC, 1))
        self.assertIn("new line", version_content(self.p, SPEC, 2))
        self.assertEqual(get_doc(self.p, str(get_doc(self.p, SPEC)["id"]))["path"], SPEC)
        with self.assertRaises(BoardError):
            version_content(self.p, SPEC, 9)

    def test_version_content_takes_a_windows_ref(self):
        # Catches: show finding the doc but --version failing on a backslash ref.
        self.write(SPEC, "# Shop\n\nold line\n")
        sync(self.p)
        self.assertIn("old line", version_content(self.p, "docs\\specs\\shop.md", 1))


if __name__ == "__main__":
    unittest.main()

