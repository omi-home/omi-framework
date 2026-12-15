"""Importing the CLI loads only what a command uses: no network or web modules."""
import subprocess
import sys
import unittest

from helpers import SCRIPTS


class CliImports(unittest.TestCase):
    def test_cli_loads_no_network_or_web_modules(self):
        # Catches: `list`/`show` paying for urllib, the web server or provider model fetching at import time.
        code = ("import sys; sys.path.insert(0, %r); import omi_board.cli; "
                "print('\\n'.join(sorted(sys.modules)))" % str(SCRIPTS))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        loaded = set(r.stdout.split())
        # The catalog adapter module itself is fine (it defers urllib.request to a fetch);
        # what must stay out is the network stack and the web server.
        for mod in ("urllib.request", "http.client", "omi_board.web"):
            self.assertNotIn(mod, loaded)


if __name__ == "__main__":
    unittest.main()
