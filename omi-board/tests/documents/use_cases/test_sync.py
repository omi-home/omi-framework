"""sync use case (moved from test_documents.py's direct sync cases)."""
import tempfile
import unittest

from helpers import make_root
from omi_board.documents.use_cases.show_docs import get_doc, list_docs
from omi_board.documents.use_cases.sync import sync
from omi_board.entry.wiring import documents_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError

SPEC = "docs/specs/shop.md"


class Sync(unittest.TestCase):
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

    def versions(self, rel):
        return self.conn.execute(
            "SELECT count(*) FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.path=?",
            (rel,)).fetchone()[0]

    def test_new_spec_is_draft_v1(self):
        self.write(SPEC, "intro\n# Shop\n\nbody\n")
        self.assertEqual(sync(self.p), {"added": [SPEC], "versioned": [], "missing": []})
        doc = get_doc(self.p, SPEC)
        self.assertEqual((doc["kind"], doc["title"], doc["status"], doc["latest"]), ("spec", "Shop", "draft", 1))
        self.assertEqual(doc["content"], "intro\n# Shop\n\nbody\n")
        self.assertEqual((doc["approved_number"], doc["changed_since_approval"], doc["missing"]), (None, False, False))
        self.assertEqual(get_doc(self.p, str(doc["id"]))["path"], SPEC)

    def test_crlf_and_cr_stored_as_lf_with_same_sha(self):
        # Catches: Windows text-mode CRLF changing content and sha256 of the same file.
        for rel, lf in ((SPEC, b"# Shop\nbody\n"), ("docs/design/f/a.html", b"<p>hi</p>\n")):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            target = rel.rsplit("/", 1)[0] if "design" in rel else rel
            path.write_bytes(lf.replace(b"\n", b"\r\n"))
            from omi_board.documents.adapters.doc_files import DocFiles
            crlf = DocFiles(self.root).snapshot(target)
            path.write_bytes(lf)
            self.assertNotIn("\r", crlf[2])
            self.assertEqual(crlf, DocFiles(self.root).snapshot(target))
        path = self.root / SPEC
        path.write_bytes(b"# Shop\rbody\r")
        from omi_board.documents.adapters.doc_files import DocFiles
        self.assertEqual(DocFiles(self.root).snapshot(SPEC)[2], "# Shop\nbody\n")
        path.write_bytes(b"# Shop\r\nbody\r\n")
        sync(self.p, [SPEC])
        path.write_bytes(b"# Shop\nbody\n")
        self.assertEqual(sync(self.p, [SPEC])["versioned"], [])

    def test_same_content_adds_no_version_and_edit_adds_v2(self):
        # Catches: storing an identical snapshot on every sync (board bloat).
        self.write(SPEC, "# Shop\n")
        sync(self.p)
        self.assertEqual(sync(self.p), {"added": [], "versioned": [], "missing": []})
        self.assertEqual(self.versions(SPEC), 1)
        self.write(SPEC, "# Shop\n\nmore\n")
        self.assertEqual(sync(self.p, [SPEC])["versioned"], [SPEC])
        self.assertEqual((self.versions(SPEC), get_doc(self.p, SPEC)["latest"]), (2, 2))

    def test_history_is_append_only_and_revert_is_unchanged(self):
        # Catches: an undone edit rewriting history, or still flagged as changed since approval.
        rel = "docs/design/orders"
        self.write(f"{rel}/a.html", "A\n"); self.write(f"{rel}/approved", "")
        sync(self.p)                                   # v1 approved (legacy)
        self.write(f"{rel}/a.html", "B\n"); sync(self.p)
        self.assertTrue(get_doc(self.p, rel)["changed_since_approval"])
        self.write(f"{rel}/a.html", "A\n")
        self.assertEqual(sync(self.p)["versioned"], [rel])
        doc = get_doc(self.p, rel)
        self.assertEqual((doc["latest"], doc["approved_number"], doc["changed_since_approval"]), (3, 1, False))
        rows = self.conn.execute("SELECT number, sha256 FROM document_versions WHERE document_id=? ORDER BY number",
                                 (doc["id"],)).fetchall()
        self.assertEqual([r[0] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0][1], rows[2][1])

    def test_plan_title_drops_plan_suffix(self):
        self.write("docs/plans/a.md", "# Shop Implementation Plan\n")
        self.write("docs/plans/b.md", "# Cart Plan\n")
        sync(self.p)
        titles = {d["path"]: (d["kind"], d["title"]) for d in list_docs(self.p, kind="plan")}
        self.assertEqual(titles, {"docs/plans/a.md": ("plan", "Shop"), "docs/plans/b.md": ("plan", "Cart")})

    def test_design_folder_with_image_and_legacy_approved(self):
        # Catches: an image read as text (or failing sync), and the old `approved` marker lost on migration.
        rel = "docs/design/orders"
        self.write(f"{rel}/a.html", "<p>hi</p>\n")
        (self.root / rel / "b.png").write_bytes(b"\x89PNG\x00\xff")
        self.write(f"{rel}/approved", "")
        self.assertEqual(sync(self.p)["added"], [rel])
        doc = get_doc(self.p, rel + "/")
        self.assertEqual((doc["kind"], doc["title"]), ("design", "orders"))
        self.assertIn("--- a.html\n<p>hi</p>\n", doc["content"])
        self.assertIn("--- b.png (not stored)", doc["content"])
        self.assertNotIn("approved", doc["content"])
        self.assertEqual((doc["status"], doc["approved_by"], doc["approved_number"]), ("approved", "legacy", 1))
        self.assertFalse(doc["changed_since_approval"])
        self.write(f"{rel}/a.html", "<p>bye</p>\n")
        sync(self.p)
        doc = get_doc(self.p, rel)
        self.assertEqual((doc["status"], doc["latest"], doc["changed_since_approval"]), ("approved", 2, True))

    def test_deleted_file_is_missing_and_kept(self):
        self.write(SPEC, "# Shop\n")
        sync(self.p)
        (self.root / SPEC).unlink()
        self.assertEqual(sync(self.p)["missing"], [SPEC])
        doc = get_doc(self.p, SPEC)
        self.assertEqual((doc["missing"], doc["latest"], doc["content"]), (True, 1, "# Shop\n"))
        listed = list_docs(self.p)
        self.assertEqual([(d["path"], d["missing"]) for d in listed], [(SPEC, True)])
        self.assertNotIn("content", listed[0])

    def test_path_outside_doc_folders_refused(self):
        self.write("README.md", "# R\n")
        with self.assertRaises(BoardError):
            sync(self.p, ["README.md"])

    def test_dot_parts_refused(self):
        # Catches: `docs/design/..` taken as a design folder named ".." (the whole docs/ tree).
        from omi_board.documents.adapters.doc_files import DocFiles
        for rel in ("docs/design/..", "docs/design/.", "docs//specs/a.md", "docs/specs/../plans/a.md"):
            with self.assertRaises(BoardError, msg=rel):
                DocFiles(self.root).snapshot(rel)


if __name__ == "__main__":
    unittest.main()
