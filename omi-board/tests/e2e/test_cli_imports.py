"""Importing the CLI loads only what a command uses: no network or web modules."""
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS


class CliImports(unittest.TestCase):
    def test_cli_loads_no_network_or_web_modules(self):
        # Catches: `list`/`show` paying for urllib, the web server or provider model fetching at import time.
        code = ("import sys; sys.path.insert(0, %r); import omi_board.entry.cli.main; "
                "print('\\n'.join(sorted(sys.modules)))" % str(SCRIPTS))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        loaded = set(r.stdout.split())
        for mod in ("urllib.request", "http.client", "http.server",
                    "omi_board.entry.web.server"):
            self.assertNotIn(mod, loaded)
        # The catalog adapter must not read plugin.json at import: its User-Agent is only
        # computed on the first fetch.
        code = ("import sys; sys.path.insert(0, %r); "
                "from omi_board.accounts.adapters import model_catalog_http as m; "
                "print(m.user_agent.cache_info().hits + m.user_agent.cache_info().currsize)" % str(SCRIPTS))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        self.assertEqual(r.stdout.strip(), "0")

    def _assert_no_quota(self, code):
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        loaded = set(r.stdout.split())
        self.assertEqual([m for m in sorted(loaded) if m.startswith("omi_board.quota")], [])
        self.assertNotIn("omi_board.accounts.adapters.model_catalog_http", loaded)

    def test_importing_the_cli_loads_no_quota_modules(self):
        # Catches: module-level quota / model-catalog imports that every command pays for.
        self._assert_no_quota("import sys; sys.path.insert(0, %r); import omi_board.entry.cli.main; "
                              "print('\\n'.join(sorted(sys.modules)))" % str(SCRIPTS))

    def test_list_loads_no_quota_modules(self):
        with tempfile.TemporaryDirectory() as root:
            code = ("import sys; sys.path.insert(0, %r); from omi_board.entry.cli import main; "
                    "print(main.main(['--root', %r, 'list']), file=sys.stderr); "
                    "print('\\n'.join(sorted(sys.modules)))" % (str(SCRIPTS), root))
            self._assert_no_quota(code)


if __name__ == "__main__":
    unittest.main()
