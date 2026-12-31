"""show_docs use case: get_doc, list_docs, version_content (moved from test_documents.py)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.approve import approve
from omi_board.documents.use_cases.plan_review import record
from omi_board.documents.use_cases.show_docs import get_doc, list_docs, version_content
from omi_board.documents.use_cases.sync import sync
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"
PLAN = "docs/plans/p.md"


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

    def test_version_content_refuses_a_windows_ref(self):
        # Catches: a backslash ref matching the doc instead of "no document <ref>" (old _row did no norm).
        self.write(SPEC, "# Shop\n\nold line\n")
        sync(self.p)
        with self.assertRaisesRegex(BoardError, "no document docs"):
            version_content(self.p, "docs\\specs\\shop.md", 1)

    def test_get_doc_refuses_a_dot_part_ref_with_norms_message(self):
        # Catches: get_doc (old _norm first) answering "no document ../x" instead of the dot-part message.
        with self.assertRaisesRegex(BoardError, "a document path has no empty, '.' or '..' part"):
            get_doc(self.p, "../x")
        with self.assertRaisesRegex(BoardError, "a document path has no empty, '.' or '..' part"):
            get_doc(self.p, "docs/../x.md")

    def test_list_docs_review_of_a_plan_never_reviewed_and_of_a_spec(self):
        self.write(SPEC, "# Shop\n")
        self.write(PLAN, "# P\n\n### Task 1: A\n\n**Interfaces:**\n- `a()`\n")
        sync(self.p)
        self.assertEqual({d["path"]: d["review"] for d in list_docs(self.p)}, {SPEC: "-", PLAN: "-"})

    def test_list_docs_review_clean_and_open_findings(self):
        self.write(PLAN, "# P\n\n### Task 1: A\n\n**Interfaces:**\n- `a()`\n")
        sync(self.p)
        record(self.p, PLAN, version=1, round=1, findings=[])
        self.assertEqual([d["review"] for d in list_docs(self.p, kind="plan")], ["clean"])
        record(self.p, PLAN, version=1, round=1, findings=[
            {"severity": "bug", "line_start": 5, "text": "one"},
            {"severity": "risk", "line_start": 5, "text": "two"},
        ])
        self.assertEqual([d["review"] for d in list_docs(self.p, kind="plan")], ["open 2"])

    def test_list_docs_review_skipped_shows_reason(self):
        self.write(PLAN, "# P\n")
        approve(self.p, PLAN, no_review="no quota")
        self.assertEqual([d["review"] for d in list_docs(self.p, kind="plan")], ["skipped (no quota)"])

    def test_list_docs_with_an_unreadable_approved_text_and_a_newer_version(self):
        unreadable = "# P\n\n### Task 1: A\n\n**Files:**\n- Changed: a.py\n"
        readable = "# P\n\n### Task 1: A\n\n**Interfaces:**\n- `a()`\n"
        other = "docs/plans/q.md"
        self.write(PLAN, unreadable)
        sync(self.p)
        doc_id = self.p.documents.require(PLAN)["id"]
        self.p.documents.set_approved(doc_id, self.p.documents.latest_version(doc_id), "user")
        self.write(PLAN, readable)
        self.write(other, readable)
        sync(self.p)
        rows = {d["path"]: d["review"] for d in list_docs(self.p, kind="plan")}
        self.assertEqual(rows, {PLAN: "-", other: "-"})


if __name__ == "__main__":
    unittest.main()

