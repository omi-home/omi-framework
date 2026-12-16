"""Settings writes end to end through the live server: CSRF, accounts, profiles and the probe/fetch routes."""
import http.client
import json
import tempfile
import threading
import unittest
from unittest import mock

from helpers import make_root, run_cli
from omi_board.entry.web import routes, server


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

    def test_get_has_csrf_and_no_secret(self):
        # Catches: a page that cannot write (no token) or a token that changes per request.
        status, data = self.request("GET", "/api/settings")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data["csrf"]), 32)
        self.assertEqual(data["csrf"], self.csrf())
        self.assertIn("settings", data)
        self.assertNotIn("secret", json.dumps(data["accounts"]).replace("secret_hint", "").replace("has_secret", ""))

    def test_write_refused_without_token_or_origin(self):
        # Catches: a cross-site page (CSRF) or a request without the server's token changing settings.
        body = {"name": "sub", "kind": "subscription"}
        status, _ = self.write("POST", "/api/settings/account", None, **{"X-CSRF-Token": None})
        self.assertEqual(status, 403)
        status, _ = self.write("POST", "/api/settings/account", body, Origin=f"http://localhost:{self.port}")
        self.assertEqual(status, 200)

    def test_items_stay_read_only(self):
        # Catches: a write method reaching an item route.
        self.assertEqual(self.write("POST", "/api/item/OMI-1", {})[0], 405)
        self.assertEqual(self.write("PATCH", "/api/settings/account", {})[0], 405)
        self.assertEqual(self.write("POST", "/api/settings/nowhere", {})[0], 405)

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


if __name__ == "__main__":
    unittest.main()
