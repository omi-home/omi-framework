"""Settings writes end to end through the live server: CSRF, accounts, profiles and the probe/fetch routes."""
import contextlib
import http.client
import io
import json
import re
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import make_root, run_cli
from omi_board.accounts.adapters.model_catalog_http import ModelCatalogHttp
from omi_board.accounts.use_cases.secret_of import secret_of as secret_of_case
from omi_board.entry.web import routes, server
from omi_board.entry.wiring import accounts_ports
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.domain.errors import BoardError


class SettingsApi(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "feature", "Shop")
        self.server = server.make_server(self.root, 0)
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

    def test_account_quota_fields_routes(self):
        # Catches: the account dialog's quota source, min balance or URL refused as unknown fields.
        status, data = self.write("POST", "/api/settings/account", {"name": "sub", "kind": "subscription",
                                                                    "quota_source": "claude-subscription"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["accounts"][0]["quota_source"], "claude-subscription")
        self.assertEqual(data["quota_sources"][0]["id"], "claude-subscription")
        status, data = self.write("PUT", "/api/settings/account/sub", {"min_balance": 5})
        self.assertEqual(status, 400)
        self.assertIn("min_balance needs a balance quota source", data["error"])
        status, data = self.write("PUT", "/api/settings/account/sub", {"quota_source": None, "quota_url": None})
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["accounts"][0]["quota_source"])

    def test_profile_enabled_route(self):
        # Catches: the Use switch on a profile card refused as an unknown field, or saved without the CSRF check.
        status, _ = self.write("PUT", "/api/settings/profile/engineer", {"enabled": False}, **{"X-CSRF-Token": None})
        self.assertEqual(status, 403)
        status, data = self.write("PUT", "/api/settings/profile/engineer", {"enabled": False})
        self.assertEqual(status, 200, data)
        self.assertFalse(next(p for p in data["profiles"] if p["name"] == "engineer")["enabled"])
        status, data = self.write("PUT", "/api/settings/profile/engineer", {"enabled": True})
        self.assertTrue(next(p for p in data["profiles"] if p["name"] == "engineer")["enabled"])

    def test_profile_off_hours_route(self):
        # Catches: off_hours refused as an unknown field on profile writes, or a wrong type reaching the use case.
        off = "mon-fri 08:00-11:00,13:00-17:00"
        status, data = self.write("POST", "/api/settings/profile",
                                  {"name": "p", "role": "engineer", "model": "sonnet", "effort": "low",
                                   "off_hours": off})
        self.assertEqual(status, 200, data)
        p = next(p for p in data["profiles"] if p["name"] == "p")
        self.assertEqual(p["off_hours"], off)
        self.assertIn("off_until", p)
        status, data = self.write("PUT", "/api/settings/profile/p", {"off_hours": "sat 9:00-10:00"})
        self.assertEqual(status, 200, data)
        self.assertEqual(next(p for p in data["profiles"] if p["name"] == "p")["off_hours"], "sat 09:00-10:00")
        status, data = self.write("PUT", "/api/settings/profile/p", {"off_hours": None})
        self.assertEqual(status, 200, data)
        self.assertIsNone(next(p for p in data["profiles"] if p["name"] == "p")["off_hours"])
        status, data = self.write("PUT", "/api/settings/profile/p", {"off_hours": 5})
        self.assertEqual((status, data), (400, {"error": "field off_hours must be a string or null"}))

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

    def oversized(self, length):
        """A raw client that has sent the headers of a write announcing `length` body bytes, and nothing else."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(sock.close)
        sock.sendall(f"POST /api/settings/account HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                     f"Origin: {self.origin}\r\nX-CSRF-Token: {self.server.csrf}\r\n"
                     f"Content-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode("ascii"))
        return sock

    def until_closed(self, sock):
        """Everything the server sends until it closes; a reset counts as closed."""
        got = b""
        with contextlib.suppress(ConnectionError):
            while chunk := sock.recv(65536):
                got += chunk
        return got

    def read_answer(self, sock):
        """(status, body) of the next answer on `sock`, reading no more than its Content-Length."""
        got = b""
        while b"\r\n\r\n" not in got:
            chunk = sock.recv(65536)
            self.assertTrue(chunk, "closed before the answer")
            got += chunk
        head, _, body = got.partition(b"\r\n\r\n")
        length = next(int(line.partition(b":")[2]) for line in head.split(b"\r\n")[1:]
                      if line.lower().startswith(b"content-length:"))
        while len(body) < length:
            chunk = sock.recv(65536)
            self.assertTrue(chunk, "closed inside the answer")
            body += chunk
        return int(head.split(b" ")[1]), body[:length]

    def test_413_reaches_a_client_that_sends_the_whole_body_first(self):
        # Catches: closing with the body unread, which resets the connection (Windows) and loses the answer.
        body = b"x" * 70 * 1024
        for attempt in range(20):
            sock = self.oversized(len(body))
            sock.sendall(body)
            start = time.monotonic()
            head, _, answer = self.until_closed(sock).partition(b"\r\n\r\n")
            self.assertIn(b" 413 ", head.split(b"\r\n")[0], attempt)
            self.assertEqual(json.loads(answer), {"error": f"body over {server.MAX_BODY} bytes"}, attempt)
            # The whole announced body is in: no waiting for the time limit.
            self.assertLess(time.monotonic() - start, server.DRAIN_SECONDS, attempt)

    def test_413_client_that_stops_sending_is_closed(self):
        # Catches: a silent client holding the thread for ever, or a close with no time to send the body.
        with mock.patch.object(server, "DRAIN_SECONDS", 0.5):
            start = time.monotonic()
            got = self.until_closed(self.oversized(10 * 1024 * 1024))
            elapsed = time.monotonic() - start
        self.assertIn(b" 413 ", got)
        self.assertGreaterEqual(elapsed, 0.4)
        self.assertLess(elapsed, 3)

    def test_413_slow_client_is_closed(self):
        # Catches: a time limit per read instead of in total, which a trickle of bytes never reaches.
        with mock.patch.object(server, "DRAIN_SECONDS", 0.5):
            sock = self.oversized(10 * 1024 * 1024)
            start = time.monotonic()
            with self.assertRaises(ConnectionError):   # the send after the server closed
                while time.monotonic() - start < 5:
                    sock.sendall(b"x")
                    time.sleep(0.05)
        self.assertGreaterEqual(time.monotonic() - start, 0.4)

    def test_413_drain_stops_at_the_byte_limit(self):
        # Catches: a client that sends without end being read for as long as the time limit allows.
        with mock.patch.object(server, "DRAIN_BYTES", 4096), mock.patch.object(server, "DRAIN_SECONDS", 30):
            sock = self.oversized(10 * 1024 * 1024)
            start = time.monotonic()
            with contextlib.suppress(ConnectionError):
                sock.sendall(b"x" * 8192)
            self.until_closed(sock)
        self.assertLess(time.monotonic() - start, 5)

    def delayed_write(self, head):
        """A raw client that has sent only the headers of a write announcing a body not yet sent."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(sock.close)
        sock.sendall(head.encode("ascii"))
        return sock

    def assert_answer_then_body_is_read(self, sock, body, status):
        """The answer arrives before the body; the server then waits for that body instead of closing."""
        got, _ = self.read_answer(sock)
        self.assertEqual(got, status)
        # Closing with the body unread still delivers the answer on Linux (on Windows it loses it),
        # so watch for the close: a draining server is still waiting for the announced body.
        sock.settimeout(0.05)
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            try:
                peeked = sock.recv(1, socket.MSG_PEEK)
            except (TimeoutError, BlockingIOError):
                continue
            self.fail("server closed with the body unread" if not peeked else f"unexpected bytes: {peeked!r}")
        sock.settimeout(10)
        start = time.monotonic()
        sock.sendall(body)
        self.assertEqual(self.until_closed(sock), b"")
        self.assertLess(time.monotonic() - start, server.DRAIN_SECONDS)   # read, not the time limit

    def test_refused_writes_answer_before_the_body_arrives(self):
        # Catches: a 405/403/400 refusal closing with the body unread, which on Windows resets the
        # connection when the body is in a later segment and the client never sees the answer (F-224).
        body = b'{"name": "sub", "kind": "subscription"}'
        length = f"Content-Length: {len(body)}\r\n"
        host = f"Host: 127.0.0.1:{self.port}\r\n"
        good = f"Origin: {self.origin}\r\nX-CSRF-Token: {self.server.csrf}\r\n"
        json_type = "Content-Type: application/json\r\n"
        cases = [
            (405, f"POST /api/settings/nowhere HTTP/1.1\r\n{host}{good}{json_type}{length}\r\n"),
            (403, f"POST /api/settings/account HTTP/1.1\r\n{host}"
                  f"Origin: {self.origin}\r\nX-CSRF-Token: nope\r\n{json_type}{length}\r\n"),
            (400, f"POST /api/settings/account HTTP/1.1\r\n{host}{good}Content-Type: text/plain\r\n{length}\r\n"),
            (403, f"POST /api/settings/account HTTP/1.1\r\nHost: evil.example\r\n{good}{json_type}{length}\r\n"),
            (405, f"PATCH /api/settings/account HTTP/1.1\r\n{host}{good}{json_type}{length}\r\n"),
        ]
        for status, head in cases:
            with self.subTest(head=head):
                self.assert_answer_then_body_is_read(self.delayed_write(head), body, status)
                self.assertEqual(self.request("GET", "/api/settings")[0], 200)   # next connection works
        self.assertEqual(self.accounts(), [])

    def test_refused_write_with_bad_content_length_drains_nothing(self):
        # Catches: a missing/invalid Content-Length on a refusal being drained (or crashing on int()).
        head = (f"POST /api/settings/account HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                f"Origin: {self.origin}\r\nX-CSRF-Token: nope\r\n"
                "Content-Type: application/json\r\nContent-Length: abc\r\n\r\n")
        sock = self.delayed_write(head)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.read_answer(sock)[0], 403)
            start = time.monotonic()
            self.assertEqual(self.until_closed(sock), b"")
        self.assertNotIn("Traceback", err.getvalue())   # int("abc") must never reach the drain
        self.assertLess(time.monotonic() - start, server.DRAIN_SECONDS)   # closed at once, no drain wait
        self.assertEqual(self.request("GET", "/api/settings")[0], 200)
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
        with mock.patch.object(routes.quota_refresh, "refresh", side_effect=fake):
            status, data = self.write("POST", "/api/settings/account/sub/probe", {})
        self.assertEqual(status, 200, data)
        self.assertEqual([a["name"] for a in data["accounts"]], ["sub"])
        # Minutes of network must never hold the write lock: no transaction open while it runs.
        self.assertEqual(seen, [(False, "sub", "web")])
        with mock.patch.object(routes.quota_refresh, "refresh", side_effect=BoardError("probe request failed: offline")):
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
        with mock.patch.object(ModelCatalogHttp, "fetch", side_effect=BoardError("could not fetch models: 401")):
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
        with mock.patch.object(routes, "set_setting_case", side_effect=boom), mock.patch("sys.stderr", err):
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
        with mock.patch.object(routes, "set_setting_case", side_effect=TypeError("bug-secret")), \
                contextlib.redirect_stderr(err):
            status, data = self.write("PUT", "/api/settings/setting/max_parallel", {"value": 3})
        self.assertEqual((status, data), (500, {"error": "internal error"}))
        # The logged line is the board's own (not the stdlib frame that raised), and never the message.
        self.assertRegex(err.getvalue(), r"TypeError at \S*entry[/\\]web[/\\]routes\.py:\d+")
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


if __name__ == "__main__":
    unittest.main()
