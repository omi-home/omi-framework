"""Importing the CLI loads only what a command uses: no network or web modules."""
import subprocess
import sys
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
        for mod in ("urllib.request", "http.client", "http.server", "omi_board.web",
                    "omi_board.entry.web.server", "omi_board.provider_models"):
            self.assertNotIn(mod, loaded)
        # The catalog adapter is imported (for wiring) but must not read plugin.json at
        # import: its User-Agent is only computed on the first fetch.
        code = ("import sys; sys.path.insert(0, %r); import omi_board.entry.cli.main; "
                "from omi_board.accounts.adapters import model_catalog_http as m; "
                "print(m.user_agent.cache_info().hits + m.user_agent.cache_info().currsize)" % str(SCRIPTS))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        self.assertEqual(r.stdout.strip(), "0")


if __name__ == "__main__":
    unittest.main()
