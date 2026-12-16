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
from omi_board import web
from omi_board.accounts.adapters.model_catalog_http import ModelCatalogHttp
from omi_board.accounts.use_cases.secret_of import secret_of as secret_of_case
from omi_board.entry.wiring import accounts_ports, views_ports
from omi_board.shared.adapters.sqlite import schema
from omi_board.shared.adapters.sqlite.connection import open_board, open_board as board_open, open_readonly
from omi_board.shared.domain.errors import RootError
from omi_board.views.use_cases.snapshot import snapshot


@contextlib.contextmanager
def held_port():
    """A listening socket on a free port no higher than 65535 - web.PORT_TRIES, so the ports make_server tries stay
    below 65536. Where the ephemeral range reaches 65535 (macOS, Windows) the OS may hand out a higher port: retry."""
    while True:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        if sock.getsockname()[1] <= 65535 - web.PORT_TRIES:
            break
        sock.close()
    with sock:
        sock.listen()
        yield sock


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
        real, calls = web.snapshot_case, []

        def flaky(p):
            calls.append(1)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(p)
        with mock.patch.object(web, "snapshot_case", flaky):
            run_cli(self.root, "move", self.key, "--status", "done")
            snap = next_event()
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(self.status_of(snap), "done")

    def test_sse_busy_at_start_is_503(self):
        # Catches: a failed first read sent after the 200 stream headers, giving a second status line in the stream.
        def busy(p):
            raise sqlite3.OperationalError("database is locked")
        with mock.patch.object(web, "snapshot_case", busy):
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
        # Other workers under pytest -n may hold p + 1, so assert the range, not the exact port.
        with held_port() as held:
            p = held.getsockname()[1]
            server = web.make_server(self.root, p)
            try:
                host, port = server.server_address
                self.assertEqual(host, "127.0.0.1")
                self.assertTrue(p < port < p + web.PORT_TRIES, port)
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


class Poller(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")

    def tearDown(self):
        self._tmp.cleanup()

    def test_poller_refreshes_due_account_and_stops(self):
        # Catches: the poller reading accounts that are not due, dying on a failed read or a locked board, retrying a
        # failed account before its interval, or outliving the server.
        calls, ticked = [], threading.Event()

        def due(p, now, last_try):
            calls.append(("due", dict(last_try)))
            if len([c for c in calls if c[0] == "due"]) == 3:
                ticked.set()
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return ["sub"]

        def refresh(p, name, actor, now):
            calls.append(("refresh", name, actor, p.quota.conn.in_transaction))
            raise web.BoardError("no rate-limit headers in the probe answer (HTTP 401)")

        with mock.patch.object(web, "POLLER_SECONDS", 0.05), mock.patch.object(web.quota_due, "due", side_effect=due), \
                mock.patch.object(web.quota_refresh, "refresh", side_effect=refresh):
            server = web.make_server(self.root, 0)
            try:
                poller = next(t for t in threading.enumerate() if t.name == "quota-poller")
                self.assertTrue(poller.daemon)
                self.assertTrue(ticked.wait(5))
            finally:
                server.server_close()
            poller.join(2)
            self.assertFalse(poller.is_alive())
        self.assertEqual(calls[0], ("due", {}))
        self.assertEqual(calls[1], ("due", {}))   # a locked tick tries nothing and remembers nothing
        self.assertEqual(calls[2], ("refresh", "sub", "web", False))
        self.assertEqual(set(calls[3][1]), {"sub"})   # the failed read waits its interval
        self.assertEqual([c for c in calls if c[0] == "refresh"], [("refresh", "sub", "web", False)] *
                         len([c for c in calls if c[0] == "refresh"]))

    def test_poller_survives_unexpected_error(self):
        # Catches: an error other than BoardError / OperationalError (a broken HTTP answer, a board that fails to
        # open) silently ending the poller thread, so the quota goes stale until the server restarts.
        dues, refreshes, ticked = [], [], threading.Event()
        opens = []
        real_open = board_open

        def open_board(root):
            opens.append(root)
            if len(opens) == 1:
                raise web.BoardError("no board")
            return real_open(root)

        def due(p, now, last_try):
            dues.append(dict(last_try))
            if len(dues) == 3:
                ticked.set()
            return ["sub"]

        def refresh(p, name, actor, now):
            refreshes.append(name)
            raise RuntimeError("IncompleteRead")

        with mock.patch.object(web, "POLLER_SECONDS", 0.05), mock.patch.object(web.quota_due, "due", side_effect=due), \
                mock.patch.object(web.quota_refresh, "refresh", side_effect=refresh), \
                mock.patch.object(web, "open_board", side_effect=open_board):
            server = web.make_server(self.root, 0)
            try:
                poller = next(t for t in threading.enumerate() if t.name == "quota-poller")
                self.assertTrue(ticked.wait(5))
                self.assertTrue(poller.is_alive())
            finally:
                server.server_close()
            poller.join(2)
            self.assertFalse(poller.is_alive())
        self.assertEqual(dues[0], {})
        self.assertEqual(set(dues[1]), {"sub"})   # the failed account still waits its interval
        self.assertGreaterEqual(len(refreshes), 2)


class SettingsApi(unittest.TestCase):
    """The settings write API: CSRF token, Origin, content type, body size, route table."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.server = web.make_server(self.root, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode("utf-8")
            conn.request(method, path, body=data, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, raw
        finally:
            conn.close()

    def csrf(self):
        status, data = self.request("GET", "/api/settings")
        self.assertEqual(status, 200)
        return data["csrf"]

    def write(self, method, path, body, **override):
        headers = {"X-CSRF-Token": self.csrf(), "Origin": self.origin, "Content-Type": "application/json"}
        headers.update(override)
        return self.request(method, path, body, {k: v for k, v in headers.items() if v is not None})

    def accounts(self):
        conn = sqlite3.connect(self.root / ".omi/board/board.db")
        try:
            return [r[0] for r in conn.execute("SELECT name FROM accounts")]
        finally:
            conn.close()

    def test_get_has_csrf_and_no_secret(self):
        # Catches: a page that cannot write (no token) or a token that changes per request.
        status, data = self.request("GET", "/api/settings")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["csrf"]), 32)
        self.assertEqual(data["csrf"], self.csrf())
        self.assertIn("settings", data)
        self.assertNotIn("secret", json.dumps(data["accounts"]).replace("secret_hint", "").replace("has_secret", ""))

    def test_add_account_with_secret(self):
        # Catches: a secret echoed back in the response, or not sealed into the db.
        status, data = self.write("POST", "/api/settings/account",
                                  {"name": "sub", "kind": "subscription", "secret": "sk-abc12345"})
        self.assertEqual(status, 200, data)
        self.assertNotIn("sk-abc12345", json.dumps(data))
        self.assertNotIn("csrf", data)
        account = next(a for a in data["accounts"] if a["name"] == "sub")
        self.assertTrue(account["has_secret"])
        self.assertEqual(account["secret_hint"][-4:], "2345")
        conn = open_board(self.root)
        try:
            self.assertEqual(secret_of_case(accounts_ports(conn), "sub"), "sk-abc12345")
            self.assertEqual(conn.execute("SELECT actor FROM settings_events LIMIT 1").fetchone()[0], "web")
        finally:
            conn.close()

    def test_write_refused_without_token_or_origin(self):
        # Catches: a cross-site page (CSRF) or a request without the server's token changing settings.
        body = {"name": "sub", "kind": "subscription"}
        cases = {"no token": {"X-CSRF-Token": None}, "wrong token": {"X-CSRF-Token": "nope"},
                 "evil origin": {"Origin": "http://evil.example"}, "no origin": {"Origin": None},
                 "foreign host": {"Host": "evil.example"}}
        for label, override in cases.items():
            status, _ = self.write("POST", "/api/settings/account", None, **override)  # no body: F-26
            self.assertEqual(status, 403, label)
        status, _ = self.write("POST", "/api/settings/account", None, **{"Content-Type": "text/plain"})
        self.assertEqual(status, 400)
        self.assertEqual(self.accounts(), [])
        status, _ = self.write("POST", "/api/settings/account", body, Origin=f"http://localhost:{self.port}")
        self.assertEqual(status, 200)

    def test_delete_pinned_account_names_profile(self):
        # Catches: a BoardError surfacing as 500 or a dropped connection instead of 400 with the rule.
        status, data = self.write("POST", "/api/settings/account",
                                  {"name": "ds", "kind": "api", "protocol": "anthropic-messages",
                                   "auth_header": "x-api-key"})
        self.assertEqual(status, 200, data)
        status, data = self.write("PUT", "/api/settings/account/ds/models", {"add": ["deepseek-chat"]})
        self.assertEqual(status, 200, data)
        status, data = self.write("POST", "/api/settings/profile",
                                  {"name": "cheap", "role": "engineer", "model": "deepseek-chat",
                                   "effort": "low", "account": "ds"})
        self.assertEqual(status, 200, data)
        status, data = self.write("DELETE", "/api/settings/account/ds", None)
        self.assertEqual(status, 400)
        self.assertIn("cheap", data["error"])
        self.assertEqual(self.accounts(), ["ds"])

    def test_models_fast_not_in_list(self):
        # Catches: a fast model outside the account's list being stored.
        self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription"})
        self.write("PUT", "/api/settings/account/sub/models", {"add": ["haiku"]})
        status, data = self.write("PUT", "/api/settings/account/sub/models", {"fast": "gpt-x"})
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        status, data = self.write("PUT", "/api/settings/account/sub/models", {"fast": "haiku"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["accounts"][0]["fast_model"], "haiku")

    def test_profile_enabled_route(self):
        # Catches: the Use switch on a profile card refused as an unknown field, or saved without the CSRF check.
        status, _ = self.write("PUT", "/api/settings/profile/engineer", {"enabled": False}, **{"X-CSRF-Token": None})
        self.assertEqual(status, 403)
        status, data = self.write("PUT", "/api/settings/profile/engineer", {"enabled": False})
        self.assertEqual(status, 200, data)
        self.assertFalse(next(p for p in data["profiles"] if p["name"] == "engineer")["enabled"])
        status, data = self.write("PUT", "/api/settings/profile/engineer", {"enabled": True})
        self.assertTrue(next(p for p in data["profiles"] if p["name"] == "engineer")["enabled"])

    def test_setting_priority_profile_routes(self):
        # Catches: a listed route missing from the table.
        status, data = self.write("PUT", "/api/settings/setting/max_parallel", {"value": 3})
        self.assertEqual((status, data["settings"]["max_parallel"]), (200, 3), data)
        for name in ("a", "b"):
            self.write("POST", "/api/settings/account", {"name": name, "kind": "subscription"})
            self.write("PUT", f"/api/settings/account/{name}/models", {"add": ["sonnet"]})
        status, data = self.write("PUT", "/api/settings/account/b/priority", {"priority": 1})
        self.assertEqual([a["name"] for a in data["accounts"]][:2], ["b", "a"], data)
        status, data = self.write("PUT", "/api/settings/account/b", {"rename": "c", "enabled": False})
        self.assertEqual(status, 200, data)
        self.assertIn("c", self.accounts())
        status, data = self.write("PUT", "/api/settings/profile/engineer", {"effort": "high"})
        self.assertEqual(status, 200, data)
        status, data = self.write("POST", "/api/settings/profile", {"name": "spare", "role": "engineer",
                                                                     "model": "sonnet", "effort": "low"})
        self.assertEqual(status, 200, data)
        status, data = self.write("DELETE", "/api/settings/profile/spare", None)
        self.assertEqual(status, 200, data)
        self.assertNotIn("spare", [p["name"] for p in data["profiles"]])
        status, data = self.write("DELETE", "/api/settings/profile/reviewer", None)
        self.assertEqual(status, 200, data)
        status, data = self.write("DELETE", "/api/settings/profile/reviewer-medium", None)
        self.assertEqual(status, 400, data)
        self.assertIn("at least one reviewer", data["error"])

    def test_profile_level_and_position_routes(self):
        # Catches: the level or the order not settable from the page, or the position route open to CSRF.
        self.write("DELETE", "/api/settings/profile/engineer-low", None)
        status, data = self.write("POST", "/api/settings/profile", {"name": "b", "role": "engineer",
                                                                     "model": "sonnet", "effort": "low",
                                                                     "level": "low"})
        self.assertEqual(status, 200, data)
        status, data = self.write("POST", "/api/settings/profile", {"name": "a", "role": "engineer",
                                                                     "model": "sonnet", "effort": "low"})
        status, data = self.write("PUT", "/api/settings/profile/a", {"level": "low"})
        self.assertEqual(status, 200, data)
        status, _ = self.write("PUT", "/api/settings/profile/a/position", {"position": 1}, **{"X-CSRF-Token": None})
        self.assertEqual(status, 403)
        status, data = self.write("PUT", "/api/settings/profile/a/position", {"position": 1})
        self.assertEqual(status, 200, data)
        self.assertEqual([(p["name"], p["position"]) for p in data["profiles"] if p["level"] == "low" and p["role"] == "engineer"],
                         [("a", 1), ("b", 2)])
        status, data = self.write("PUT", "/api/settings/profile/a/position", {"position": True})
        self.assertEqual(status, 400, data)

    def test_items_stay_read_only(self):
        # Catches: a write method reaching an item route.
        self.assertEqual(self.write("POST", "/api/item/OMI-1", {})[0], 405)
        self.assertEqual(self.write("PATCH", "/api/settings/account", {})[0], 405)
        self.assertEqual(self.write("POST", "/api/settings/nowhere", {})[0], 405)

    def test_body_too_large(self):
        # Catches: an unbounded body read (memory) on the write path.
        status, _ = self.write("POST", "/api/settings/account",
                               {"name": "sub", "kind": "subscription", "pad": "x" * 70 * 1024})
        self.assertEqual(status, 413)
        self.assertEqual(self.accounts(), [])

    def test_bad_json_is_400(self):
        # Catches: a malformed body raising inside the handler.
        self.assertEqual(self.write("POST", "/api/settings/account", b"{nope")[0], 400)
        self.assertEqual(self.write("POST", "/api/settings/account", [1])[0], 400)
        self.assertEqual(self.write("POST", "/api/settings/account", {"name": "x", "kind": "subscription",
                                                                       "bogus": 1})[0], 400)
        status, data = self.write("POST", "/api/settings/account", {"name": "x", "kind": "subscription"},
                                  **{"Content-Length": "abc"})
        self.assertEqual((status, data), (400, {"error": "bad Content-Length"}))
        self.assertEqual(self.accounts(), [])


    def test_probe_route(self):
        # Catches: the ⟳ endpoint skipping the write checks, or answering anything but the new show.
        self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription", "secret": "tok-0000"})
        status, _ = self.write("POST", "/api/settings/account/sub/probe", {}, **{"X-CSRF-Token": None})
        self.assertEqual(status, 403)
        seen = []
        fake = lambda p, name, actor, now: seen.append((p.quota.conn.in_transaction, name, actor)) or {}
        with mock.patch.object(web.quota_refresh, "refresh", side_effect=fake):
            status, data = self.write("POST", "/api/settings/account/sub/probe", {})
        self.assertEqual(status, 200, data)
        self.assertEqual([a["name"] for a in data["accounts"]], ["sub"])
        # Minutes of network must never hold the write lock: no transaction open while it runs.
        self.assertEqual(seen, [(False, "sub", "web")])
        with mock.patch.object(web.quota_refresh, "refresh", side_effect=web.BoardError("probe request failed: offline")):
            status, data = self.write("POST", "/api/settings/account/sub/probe", {})
        self.assertEqual((status, data), (400, {"error": "probe request failed: offline"}))

    def test_fetch_models_route(self):
        # Catches: the fetch endpoint skipping the write checks, answering the show instead of the names, or eating errors.
        self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription", "secret": "tok-0000"})
        status, _ = self.write("POST", "/api/settings/account/sub/fetch-models", None, **{"X-CSRF-Token": None})  # no body: F-26
        self.assertEqual(status, 403)
        seen = []

        def fake(self, account, secret):
            seen.append((account["kind"], secret))
            return ["claude-a", "claude-b"]
        with mock.patch.object(ModelCatalogHttp, "fetch", fake):
            status, data = self.write("POST", "/api/settings/account/sub/fetch-models", {})
        self.assertEqual((status, data), (200, {"models": ["claude-a", "claude-b"]}))
        self.assertEqual(seen, [("subscription", "tok-0000")])
        with mock.patch.object(ModelCatalogHttp, "fetch", side_effect=web.BoardError("could not fetch models: 401")):
            status, data = self.write("POST", "/api/settings/account/sub/fetch-models", {})
        self.assertEqual((status, data), (400, {"error": "could not fetch models: 401"}))
        status, data = self.write("POST", "/api/settings/account/sub/fetch-models", {"add": ["x"]})
        self.assertEqual(status, 400)

    def test_wrong_field_types_are_400(self):
        # Catches: a JSON value of the wrong type reaching settings (a list of chars, "false" read as true).
        self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription"})
        cases = [("POST", "/api/settings/account", {"name": 5, "kind": "subscription"}),
                 ("PUT", "/api/settings/account/sub/models", {"add": "x"}),
                 ("PUT", "/api/settings/account/sub/models", {"remove": ["sonnet", 3]}),
                 ("PUT", "/api/settings/account/sub", {"enabled": "false"}),
                 ("PUT", "/api/settings/setting/max_parallel", {"value": None}),
                 ("PUT", "/api/settings/setting/max_parallel", {"value": [3]})]
        for method, path, body in cases:
            status, data = self.write(method, path, body)
            self.assertEqual(status, 400, body)
            self.assertIn("error", data)
        status, data = self.request("GET", "/api/settings")
        self.assertEqual([a["name"] for a in data["accounts"]], ["sub"])
        self.assertEqual(data["accounts"][0]["models"], [])
        self.assertFalse(data["accounts"][0]["enabled"])   # no models: stored off; the bad "false" did not change it
        self.assertEqual(data["settings"]["max_parallel"], 2)

    def test_unexpected_error_is_500_json(self):
        # Catches: an unforeseen exception dropping the connection or leaking a traceback (with a secret) in the body.
        boom = RuntimeError("sk-abc12345 traceback detail")
        err = io.StringIO()
        with mock.patch.object(web, "set_setting_case", side_effect=boom), mock.patch("sys.stderr", err):
            status, data = self.write("PUT", "/api/settings/setting/max_parallel", {"value": 3})
        self.assertEqual((status, data), (500, {"error": "internal error"}))
        # F-9: a trace for the operator (type and where), never the message (it may hold a secret).
        self.assertIn("RuntimeError", err.getvalue())
        self.assertRegex(err.getvalue(), r"\.py:\d+")
        self.assertNotIn("sk-abc12345", err.getvalue())
        self.assertEqual(self.request("GET", "/api/settings")[1]["settings"]["max_parallel"], 2)

    def test_code_bug_type_error_is_500(self):
        # Catches: a TypeError from a bug in settings reported as the client's "bad field type" (F-8).
        err = io.StringIO()
        with mock.patch.object(web, "set_setting_case", side_effect=TypeError("bug-secret")), \
                contextlib.redirect_stderr(err):
            status, data = self.write("PUT", "/api/settings/setting/max_parallel", {"value": 3})
        self.assertEqual((status, data), (500, {"error": "internal error"}))
        # The logged line is the board's own (not the stdlib frame that raised), and never the message.
        self.assertRegex(err.getvalue(), r"TypeError at \S*omi_board[/\\]web\.py:\d+")
        self.assertNotIn("bug-secret", err.getvalue())

    def test_slash_in_name_refused(self):
        # Catches: an account or profile the API can never address again (its routes split names on "/").
        self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription"})
        cases = [("POST", "/api/settings/account", {"name": "a/b", "kind": "subscription"}),
                 ("PUT", "/api/settings/account/sub", {"rename": "a/b"}),
                 ("POST", "/api/settings/profile", {"name": "p/q", "role": "engineer", "model": "sonnet",
                                                     "effort": "low"}),
                 ("PUT", "/api/settings/profile/engineer", {"rename": "p/q"})]
        for method, path, body in cases:
            status, data = self.write(method, path, body)
            self.assertEqual(status, 400, body)
            self.assertIn("/", data["error"])
        status, data = self.request("GET", "/api/settings")
        self.assertEqual([a["name"] for a in data["accounts"]], ["sub"])
        self.assertNotIn("p/q", [p["name"] for p in data["profiles"]])


class AgentSlots(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.key = run_cli_json(self.root, "add", "task", "Sửa lỗi đơn hàng", "--parent", "OMI-1")["key"]
        self.other = run_cli_json(self.root, "add", "task", "Trang chủ", "--parent", "OMI-1")["key"]

    def tearDown(self):
        self._tmp.cleanup()

    def agents(self, key):
        conn = open_readonly(self.root)
        try:
            return {i["key"]: i for i in snapshot(views_ports(conn))["items"]}[key]["agents"]
        finally:
            conn.close()

    def test_agents_match_role_and_old_slot(self):
        # Catches: the board ignoring engineer runs recorded under the role name instead of the old seat number.
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "eng-1", "--outcome", "pass")
        run_cli(self.root, "agent-run", "add", self.key, "--slot", "engineer", "--outcome", "pass")
        self.assertEqual(self.agents(self.key)["engineer"]["slot"], "engineer")
        run_cli(self.root, "agent-run", "add", self.other, "--slot", "reviewer", "--outcome", "pass")
        self.assertEqual(self.agents(self.other)["review"]["slot"], "reviewer")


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
                web.serve(root, 0, False)
            code, _, err = run_cli(root, "web", "--no-open")
            self.assertEqual(code, 2)
            self.assertEqual(err, f"omi-board: {expected}\n")


if __name__ == "__main__":
    unittest.main()
