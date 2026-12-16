"""Read-only item detail for the web view."""
import tempfile
import unittest

from helpers import make_root, run_cli, run_cli_json
from omi_board.entry.wiring import views_ports
from omi_board.shared.adapters.sqlite.connection import open_readonly
from omi_board.shared.domain.errors import BoardError
from omi_board.views.use_cases.item_detail import item_detail


class ItemDetail(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Build it", "--parent", "OMI-1")["key"]
        self.conn = open_readonly(self.root)

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def detail(self, key):
        return item_detail(views_ports(self.conn), key)

    def test_documents_in_item_detail(self):
        # Catches: an item's spec/plan links not resolved to document status.
        (self.root / "docs/specs").mkdir(parents=True)
        (self.root / "docs/specs/shop.md").write_text("# Shop\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        run_cli(self.root, "link", "OMI-1", "spec", "docs/specs/shop.md")
        run_cli(self.root, "link", self.key, "branch", "task/x")
        docs = self.detail(self.key)["documents"]   # the parent's link shows on the child
        self.assertEqual([(d["path"], d["status"]) for d in docs], [("docs/specs/shop.md", "draft")])
        self.assertEqual(self.detail("OMI-1")["documents"], docs)

    def test_design_link_resolves_to_its_feature_folder(self):
        # Catches: a design link to a file inside docs/design/<feature> shown "not synced" though the folder is synced.
        (self.root / "docs/design/f").mkdir(parents=True)
        (self.root / "docs/design/f/screen.html").write_text("<p>a</p>", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        run_cli(self.root, "link", self.key, "design", "docs/design/f/screen.html")
        run_cli(self.root, "link", "OMI-1", "design", "docs/design/f/other.html")
        docs = self.detail(self.key)["documents"]
        self.assertEqual([(d["kind"], d["path"], d["status"]) for d in docs], [("design", "docs/design/f", "draft")])

    def test_item_detail(self):
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-1", "--outcome", "pass", "--cost", "0.31")
        detail = self.detail(self.key)
        for field in ("body", "history", "runs", "totals", "findings"):
            self.assertIn(field, detail)
        self.assertIn("skills", detail["runs"][0])
        with self.assertRaises(BoardError):
            self.detail("OMI-999")

    def test_item_detail_carries_level(self):
        run_cli(self.root, "edit", self.key, "--level", "low", "--risk", "high")
        self.assertEqual(self.detail(self.key)["effective_level"], "low")


if __name__ == "__main__":
    unittest.main()
