"""The read-only live web server: board, item and doc routes, SSE and the `web` command, end to end."""
import http.client
import json
import tempfile
import threading
import unittest
import urllib.request

from helpers import make_root, run_cli, run_cli_json
from omi_board.entry.web import server
from omi_board.field_feedback.adapters.sqlite_reports import SqliteReports
from omi_board.shared.adapters.sqlite.connection import open_board, transaction


class WebServer(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Sửa lỗi đơn hàng", "--parent", "OMI-1")["key"]
        self._poll = server.POLL_SECONDS
        server.POLL_SECONDS = 0.05
        self.server = server.make_server(self.root, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.clients = []

    def tearDown(self):
        for c in self.clients:
            c.close()
        self.server.shutdown()
        self.server.server_close()
        server.POLL_SECONDS = self._poll
        self._tmp.cleanup()

    def get(self, path, method="GET", headers=None):
        """(status, headers, body) over a raw connection, so the path is sent exactly as written."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, resp, resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_board_route(self):
        # Catches: a snapshot route missing or served without the charset (mangled Vietnamese in the browser).
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/board", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("charset=utf-8", resp.headers["Content-Type"])
            self.assertEqual(resp.headers["Cache-Control"], "no-store")
            self.assertIn("items", json.loads(resp.read()))

    def test_utf8_title(self):
        # Catches: ASCII escaping or a wrong encoding of non-ASCII titles.
        status, _, body = self.get("/api/board")
        self.assertIn("Sửa lỗi đơn hàng", body)
        self.assertIn("Sửa lỗi đơn hàng", [i["title"] for i in json.loads(body)["items"]])

    def test_item_route(self):
        # Catches: item detail missing, or an unknown key crashing the handler instead of a 404.
        status, _, body = self.get(f"/api/item/{self.key}")
        self.assertEqual(status, 200)
        self.assertIn("history", json.loads(body))
        status, _, body = self.get("/api/item/OMI-999")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_feedback_route(self):
        # Catches: feedback detail missing, or an unknown key crashing the handler instead of a 404.
        conn = open_board(self.root)
        try:
            with transaction(conn):
                key = SqliteReports(conn).add("bug", "omi-squad", "gate ignores paths", "text", False)
        finally:
            conn.close()
        status, _, body = self.get(f"/api/feedback/{key}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), run_cli_json(self.root, "feedback", "show", key))
        status, _, body = self.get("/api/feedback/FB-999")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_doc_routes(self):
        # Catches: doc content/diff routes missing, or an unknown path crashing instead of a JSON 404.
        (self.root / "docs/specs").mkdir(parents=True)
        spec = self.root / "docs/specs/shop.md"
        spec.write_text("# Shop\none\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        run_cli(self.root, "doc", "approve", "docs/specs/shop.md")
        spec.write_text("# Shop\ntwo\n", encoding="utf-8")
        run_cli(self.root, "doc", "sync")
        status, _, body = self.get("/api/doc?path=docs/specs/shop.md")
        doc = json.loads(body)
        self.assertEqual((status, doc["latest"], doc["content"]), (200, 2, "# Shop\ntwo\n"))
        status, _, body = self.get("/api/doc?path=docs/specs/shop.md&version=1")
        self.assertEqual((status, json.loads(body)["content"]), (200, "# Shop\none\n"))
        self.assertEqual(self.get("/api/doc?path=docs/specs/shop.md&version=9")[0], 404)
        self.assertEqual(self.get("/api/doc?path=docs/specs/shop.md&version=x")[0], 404)
        status, _, body = self.get("/api/doc-diff?path=docs/specs/shop.md")
        self.assertEqual(status, 200)
        self.assertIn("-one", json.loads(body)["diff"])
        self.assertIn("+two", json.loads(body)["diff"])
        for path in ("/api/doc?path=docs/nope.md", "/api/doc", "/api/doc-diff?path=docs/nope.md"):
            status, _, body = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main()
