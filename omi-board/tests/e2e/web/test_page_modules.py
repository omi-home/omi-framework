"""Every JS module the page imports resolves on the live server (a 404 blanks the page)."""
import http.client
import re
import tempfile
import threading
import unittest

from helpers import make_root, run_cli
from omi_board.entry.web import server


IMPORT = re.compile(r"""(?:import|export)\b[^;'"]*?\bfrom\s*["']([^"']+)["']""")
BARE = re.compile(r"""^\s*import\s*["']([^"']+)["']""", re.MULTILINE)


class PageModules(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)
        run_cli(self.root, "add", "task", "smoke")
        self.server = server.make_server(self.root, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self._tmp.cleanup()

    def get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8")
        finally:
            conn.close()

    def test_every_import_resolves(self):
        # Catches: a moved module's import path 404ing, blanking the page on load
        # (e.g. /settings/model/settings_model.js after the settings split).
        seen = set()
        queue = ["/main.js"]
        while queue:
            path = queue.pop()
            if path in seen:
                continue
            seen.add(path)
            status, body = self.get(path)
            self.assertEqual(status, 200, f"{path} returned {status}")
            folder = path.rsplit("/", 1)[0]
            for spec in IMPORT.findall(body) + BARE.findall(body):
                if not spec.startswith("."):
                    continue
                joined = f"{folder}/{spec}"
                parts = []
                for seg in joined.split("/"):
                    if seg == "..":
                        parts.pop()
                    elif seg and seg != ".":
                        parts.append(seg)
                queue.append("/" + "/".join(parts))
        self.assertIn("/settings/components/settings_page.js", seen)
        self.assertIn("/quota/components/quota_page.js", seen)


if __name__ == "__main__":
    unittest.main()
