"""omi_board.settings.use_cases.import_setting: omi-setting.json onto an empty board (direct calls)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from helpers import make_root

from omi_board.accounts.use_cases.add_account import add_account
from omi_board.entry.wiring import accounts_ports, settings_ports
from omi_board.settings.domain.settings_rules import DEFAULTS
from omi_board.settings.use_cases.import_setting import import_setting
from omi_board.settings.use_cases.show import show
from omi_board.shared.adapters.sqlite.connection import open_board, transaction
from omi_board.shared.domain.errors import BoardError

TOKEN = "oauth-tok-98765"


class ImportSettingDirect(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_no_setting_file_imports_nothing(self):
        # Catches: the use case's no-file answer (the CLI tests drive the rest through cli).
        conn = open_board(self.root)
        with transaction(conn):
            result = import_setting(settings_ports(conn, self.root), "main")
        conn.close()
        self.assertEqual(result, {"imported": False})

    def test_import_refuses_bad_setting_values_and_stores_nothing(self):
        # Catches: an imported value stored unchecked (int("abc") crashing show, runner podman accepted).
        for bad in ({"squad": {"maxParallel": "abc"}}, {"squad": {"runner": "podman"}},
                    {"squad": {"maxParallel": 0}}):
            self.root = make_root(self._tmp.name + "/ws" + str(len(bad["squad"])), {"version": 1, **bad})
            conn = open_board(self.root)
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}):
                with transaction(conn), self.assertRaises(BoardError):
                    import_setting(settings_ports(conn, self.root), "main")
            self.assertEqual(show(settings_ports(conn, self.root), "2026-12-07T10:00:00Z")["settings"], DEFAULTS)
            self.assertEqual(conn.execute("SELECT count(*) FROM squad_settings").fetchone()[0], 0)
            conn.close()

    def test_import_refused_when_an_account_is_present(self):
        # Catches: the holds-config check reading quota at now="" instead of refusing with already-holds.
        make_root(self._tmp.name + "/wsacc", {"version": 1, "squad": {"baseBranch": "develop"}})
        root = self._tmp.name + "/wsacc"
        conn = open_board(root)
        with transaction(conn):
            add_account(accounts_ports(conn), "x", "subscription", "t")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}):
            with self.assertRaises(BoardError) as cm:
                with transaction(conn):
                    import_setting(settings_ports(conn, root), "main")
        self.assertIn("already holds squad config", str(cm.exception))
        conn.close()


if __name__ == "__main__":
    unittest.main()
