"""omi_board.entry.web.server: the HTTP server, static files and the `web` command serving."""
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
import urllib.request
from pathlib import Path
from unittest import mock

from helpers import make_root, run_cli, run_cli_json
from omi_board.entry.web import server
from omi_board.entry.web.server import WEB
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import RootError


@contextlib.contextmanager
def held_port():
    """A listening socket on a free port no higher than 65535 - server.PORT_TRIES, so the ports make_server tries stay
    below 65536. Where the ephemeral range reaches 65535 (macOS, Windows) the OS may hand out a higher port: retry."""
    while True:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        if sock.getsockname()[1] <= 65535 - server.PORT_TRIES:
            break
        sock.close()
    with sock:
        sock.listen()
        yield sock


class Server(unittest.TestCase):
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
        self.assertIn("main.js", html)
        self.assertIn("app.css", html)
        for path in ("/main.js", "/app.css", "/board/model/board.js", "/markdown/model/markdown.js"):
            self.assertEqual(self.get(path)[0], 200, path)
        for f in WEB.rglob("*"):
            if f.is_file():
                text = f.read_text(encoding="utf-8")
                self.assertNotIn("http://", text, f.name)
                self.assertNotIn("https://", text, f.name)

    def test_static_and_index(self):
        # Catches: index not served at / or a missing file answered with something other than 404.
        status, resp, _ = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", resp.getheader("Content-Type"))
        self.assertEqual(self.get("/missing.js")[0], 404)

    def test_static_serves_nested_module(self):
        # Catches: a module under web/<feature>/<layer>/ not served (the JS split), or served with the wrong type.
        with tempfile.TemporaryDirectory() as tmp:
            web_root = Path(tmp) / "web"
            (web_root / "board" / "model").mkdir(parents=True)
            (web_root / "board" / "model" / "board.js").write_text("// nested\n", encoding="utf-8", newline="\n")
            with mock.patch.object(server, "WEB", web_root):
                status, resp, body = self.get("/board/model/board.js")
            self.assertEqual(status, 200)
            self.assertIn("text/javascript", resp.getheader("Content-Type"))
            self.assertEqual(body, "// nested\n")

    def test_static_refuses_escape(self):
        # Catches: a path escaping web/ serving a file outside it, absolute paths and unknown suffixes.
        with tempfile.TemporaryDirectory() as tmp:
            web_root = Path(tmp) / "web"
            web_root.mkdir()
            secret = Path(tmp) / "secret.js"
            secret.write_text("// secret\n", encoding="utf-8")
            try:   # Windows needs admin rights or Developer Mode to create a symlink
                (web_root / "link.js").symlink_to(secret)
                link = "/link.js"
            except OSError:
                link = None   # the .. / %2e%2e / absolute-path cases below still run
            with mock.patch.object(server, "WEB", web_root):
                for path in ("/../secret.js", "/%2e%2e/secret.js", f"//{secret}"):
                    status, _, body = self.get(path)
                    self.assertEqual(status, 404, path)
                    self.assertNotIn("secret", body, path)
                if link is not None:
                    status, _, body = self.get(link)
                    self.assertEqual(status, 404, link)
                    self.assertNotIn("secret", body, link)
                # A .py outside web/ is refused by the suffix check; /x.py keeps that case pinned.
                for path in ("/../store.py", "/x.py"):
                    status, _, body = self.get(path)
                    self.assertEqual(status, 404, path)
                    self.assertNotIn("def ", body, path)

    def test_static_traversal_refused(self):
        # Catches: a path escaping web/ and serving the plugin's Python source.
        for path in ("/../items.py", "/%2e%2e/cli.py", "/web/../cli.py"):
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
        real, calls = server.snapshot_case, []

        def flaky(p):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(p)
        with mock.patch.object(server, "snapshot_case", flaky):
            run_cli(self.root, "move", self.key, "--status", "done")
            snap = next_event()
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(self.status_of(snap), "done")

    def test_sse_busy_at_start_is_503(self):
        # Catches: a failed first read sent after the 200 stream headers, giving a second status line in the stream.
        def busy(p):
            raise sqlite3.OperationalError("database is locked")
        with mock.patch.object(server, "snapshot_case", busy):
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
        opened, real = [], server.open_readonly

        def spy(root):
            conn = real(root)
            opened.append(conn)
            return conn
        with mock.patch.object(server, "open_readonly", spy):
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
        # Other workers under pytest -n may hold p + 1, so assert the range, not the exact port.
        with held_port() as held:
            p = held.getsockname()[1]
            made = server.make_server(self.root, p)
            try:
                host, port = made.server_address
                self.assertEqual(host, "127.0.0.1")
                self.assertTrue(p < port < p + server.PORT_TRIES, port)
            finally:
                made.server_close()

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
                conn = open_board(root)
                conn.execute("INSERT INTO items(project_id, number, key, kind, title)"
                             " VALUES (1, 1, 'OMI-1', 'feature', 'Old')")
                conn.commit()
                conn.close()
            made = []

            def capture(*args, **kwargs):
                made.append(make_server(*args, **kwargs))
                return made[0]
            make_server = server.make_server
            with mock.patch.object(server, "make_server", capture), contextlib.redirect_stdout(io.StringIO()):
                thread = threading.Thread(target=server.serve, args=(root, 0, False), daemon=True)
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


class NewerBoard(unittest.TestCase):
    def test_web_refuses_a_newer_board(self):
        # Catches: `web` migrating then serving a board this code cannot read (or crashing on an unknown role).
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            run_cli(root, "add", "feature", "Shop")
            newer = len(schema.MIGRATIONS) + 1
            raw = sqlite3.connect(root / ".omi/board/board.db")
            raw.execute("INSERT INTO schema_version(version) VALUES (?)", (newer,))
            raw.commit(); raw.close()
            expected = f"board.db is at schema v{newer}, this omi-board knows v{len(schema.MIGRATIONS)}: update omi-board"
            with self.assertRaisesRegex(RootError, r"^" + expected.replace(".", r"\.") + r"$"):
                server.serve(root, 0, False)
            code, _, err = run_cli(root, "web", "--no-open")
            self.assertEqual(code, 2)
            self.assertEqual(err, f"omi-board: {expected}\n")


if __name__ == "__main__":
    unittest.main()
