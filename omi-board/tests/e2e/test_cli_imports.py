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
        self._assert_not_loaded(r.stdout)

    def _assert_not_loaded(self, out):
        loaded = set(out.split())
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

    def _run_cli(self, root, *argv, stdin=None):
        code = ("import sys; sys.path.insert(0, %r); from omi_board.entry.cli import main; "
                "print(main.main(%r), file=sys.stderr); print('\\n'.join(sorted(sys.modules)))"
                % (str(SCRIPTS), ["--root", root, "squad-config", *argv]))
        return subprocess.run([sys.executable, "-c", code], input=stdin or "", capture_output=True, text=True)

    def test_account_and_profile_writes_load_no_catalog_or_quota(self):
        # Catches: accounts_ports building the catalog adapter, or the profile check reading the quota registry.
        with tempfile.TemporaryDirectory() as root:
            for argv, stdin in ((("account", "add", "a1", "--kind", "api", "--protocol", "openai-chat",
                                  "--base-url", "http://x", "--secret", "-"), "s3cret\n"),
                                (("profile", "add", "p1", "--role", "reviewer", "--model", "m",
                                  "--effort", "low", "--level", "low"), None),
                                (("profile", "remove", "p1"), None)):
                r = self._run_cli(root, *argv, stdin=stdin)
                self.assertEqual(r.stderr.strip().splitlines()[-1], "0", r.stderr[-300:])
                self._assert_not_loaded(r.stdout)

    def test_set_and_profile_list_and_move_load_no_quota(self):
        # Catches: set/list/move printing through the full `show`, which loads each account's usage.
        with tempfile.TemporaryDirectory() as root:
            self._run_cli(root, "profile", "add", "p1", "--role", "reviewer", "--model", "m",
                          "--effort", "low", "--level", "low")
            for argv in (("set", "max_parallel", "3"), ("profile", "list"), ("profile", "move", "p1", "1")):
                r = self._run_cli(root, *argv)
                self.assertEqual(r.stderr.strip().splitlines()[-1], "0", r.stderr[-300:])
                self._assert_not_loaded(r.stdout)

    def test_models_fetch_loads_the_catalog(self):
        with tempfile.TemporaryDirectory() as root:
            self._run_cli(root, "account", "add", "a1", "--kind", "api", "--protocol", "openai-chat",
                          "--base-url", "http://127.0.0.1:1", "--secret", "-", stdin="s\n")
            r = self._run_cli(root, "account", "models", "a1", "--fetch")
            self.assertIn("omi_board.accounts.adapters.model_catalog_http", r.stdout.split())


if __name__ == "__main__":
    unittest.main()
