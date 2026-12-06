"""The read-only web server: routes, static files, SSE, port fallback and the `web` command."""
import contextlib
import http.client
import io
import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board import schema, web


class Web(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Sửa lỗi đơn hàng", "--parent", "OMI-1")["key"]
        self._poll = web.POLL_SECONDS
        web.POLL_SECONDS = 0.05
        self.server = web.make_server(self.root, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.clients = []

    def tearDown(self):
        for c in self.clients:
            c.close()
        self.server.shutdown()
        self.server.server_close()
        web.POLL_SECONDS = self._poll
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

    def events(self):
        """Open /api/events; return a function that reads the next `event: board` payload."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.clients.append(conn)
        conn.request("GET", "/api/events")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertIn("text/event-stream", resp.getheader("Content-Type"))

        def next_event():
            while True:
                line = resp.fp.readline().decode("utf-8")
                if not line:
                    raise AssertionError("stream closed")
                if line.startswith("event: board"):
                    return json.loads(resp.fp.readline().decode("utf-8").removeprefix("data: "))
        return conn, next_event

    def status_of(self, snap):
        return {i["key"]: i["status"] for i in snap["items"]}[self.key]

    def test_static_assets_offline(self):
        # Catches: a page that needs the network (CDN, font host) or references assets the server does not serve.
        status, _, html = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("app.js", html)
        self.assertIn("app.css", html)
        for path in ("/app.js", "/app.css", "/board.js", "/markdown.js"):
            self.assertEqual(self.get(path)[0], 200, path)
        for f in web.WEB.rglob("*"):
            if f.is_file():
                text = f.read_text(encoding="utf-8")
                self.assertNotIn("http://", text, f.name)
                self.assertNotIn("https://", text, f.name)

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

    def test_static_and_index(self):
        # Catches: index not served at / or a missing file answered with something other than 404.
        status, resp, _ = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", resp.getheader("Content-Type"))
        self.assertEqual(self.get("/missing.js")[0], 404)

    def test_static_traversal_refused(self):
        # Catches: a path escaping web/ and serving the plugin's Python source.
        for path in ("/../store.py", "/%2e%2e/cli.py", "/web/../cli.py"):
            status, _, body = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotIn("def ", body, path)

    def test_nul_path_is_404(self):
        # Catches: an embedded NUL byte raising ValueError in Path.resolve (traceback, dropped connection).
        self.assertEqual(self.get("/%00")[0], 404)

    def test_post_refused(self):
        # Catches: a write method accepted (or answered 501) on a read-only page.
        self.assertEqual(self.get("/api/board", method="POST")[0], 405)

    def test_foreign_host_refused(self):
        # Catches: DNS rebinding, a page on evil.example re-pointed to 127.0.0.1 reading the board.
        for method in ("GET", "POST"):
            self.assertEqual(self.get("/api/board", method=method, headers={"Host": "evil.example"})[0], 403, method)
        self.assertEqual(self.get("/api/board", headers={"Host": f"localhost:{self.port}"})[0], 200)

    def test_sse_pushes_on_change(self):
        # Catches: the stream not noticing a commit from another connection.
        _, next_event = self.events()
        self.assertEqual(self.status_of(next_event()), "todo")
        run_cli(self.root, "move", self.key, "--status", "done")
        start = time.monotonic()
        snap = next_event()
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(self.status_of(snap), "done")

    def test_sse_survives_failed_read(self):
        # Catches: one "database is locked" on a tick ending the stream, or the change being lost.
        _, next_event = self.events()
        next_event()
        real, calls = web.snapshot, []

        def flaky(conn):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(conn)
        with mock.patch.object(web, "snapshot", flaky):
            run_cli(self.root, "move", self.key, "--status", "done")
            snap = next_event()
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(self.status_of(snap), "done")

    def test_sse_busy_at_start_is_503(self):
        # Catches: a failed first read sent after the 200 stream headers, giving a second status line in the stream.
        def busy(conn):
            raise sqlite3.OperationalError("database is locked")
        with mock.patch.object(web, "snapshot", busy):
            status, resp, body = self.get("/api/events")
        self.assertEqual(status, 503)
        self.assertIn("application/json", resp.getheader("Content-Type"))
        self.assertIn("error", json.loads(body))

    def test_client_disconnect_keeps_server(self):
        # Catches: a closed tab killing the server or leaving it unable to answer.
        conn, next_event = self.events()
        next_event()
        conn.close()
        run_cli(self.root, "move", self.key, "--status", "done")   # the handler writes into the closed socket
        time.sleep(0.3)
        self.assertEqual(self.get("/api/board")[0], 200)

    def test_shutdown_closes_open_streams(self):
        # Catches: a stream thread outliving the server and keeping its board connection (and file handle) open.
        opened, real = [], web.open_readonly

        def spy(root):
            conn = real(root)
            opened.append(conn)
            return conn
        with mock.patch.object(web, "open_readonly", spy):
            _, next_event = self.events()
            next_event()
        self.assertTrue(opened)
        self.server.shutdown()
        self.server.server_close()   # joins the stream threads
        for conn in opened:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_port_fallback(self):
        # Catches: a busy port failing instead of moving to the next one.
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            p = held.getsockname()[1]
            server = web.make_server(self.root, p)
            try:
                self.assertEqual(server.server_address, ("127.0.0.1", p + 1))
            finally:
                server.server_close()

    def test_cli_port_out_of_range(self):
        # Catches: bind raising OverflowError (a traceback) for a port past 65535.
        for port in ("70000", "65530"):
            code, _, err = run_cli(self.root, "web", "--no-open", "--port", port)
            self.assertEqual(code, 1, port)
            self.assertTrue(err.startswith("omi-board: "), err)

    def test_serve_migrates_an_older_board(self):
        # Catches: `web` right after an upgrade answering 503 "no such table: documents" on an unmigrated board.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            with mock.patch.object(schema, "MIGRATIONS", schema.MIGRATIONS[:2]):
                run_cli(root, "add", "feature", "Old")
            made = []

            def capture(*args, **kwargs):
                made.append(make_server(*args, **kwargs))
                return made[0]
            make_server = web.make_server
            with mock.patch.object(web, "make_server", capture), contextlib.redirect_stdout(io.StringIO()):
                thread = threading.Thread(target=web.serve, args=(root, 0, False), daemon=True)
                thread.start()
                for _ in range(100):
                    if made:
                        break
                    time.sleep(0.05)
                port = made[0].server_address[1]
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/board", timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                finally:
                    made[0].shutdown()
                    thread.join(5)

    def test_cli_no_board(self):
        # Catches: `web` creating a board or serving an empty page instead of the standard error.
        with tempfile.TemporaryDirectory() as empty:
            code, _, err = run_cli(make_root(empty), "web", "--no-open")
        self.assertEqual(code, 1)
        self.assertIn("omi-board: no board yet", err)


if __name__ == "__main__":
    unittest.main()
