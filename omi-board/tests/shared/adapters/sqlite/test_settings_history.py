"""omi_board.shared.adapters.sqlite.settings_history: one settings_events row per real change."""
import tempfile
import unittest

from helpers import make_root
from omi_board.shared.adapters.sqlite.connection import open_board
from omi_board.shared.adapters.sqlite.settings_history import log_change


class SettingsHistory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conn = open_board(make_root(self._tmp.name))

    def tearDown(self):
        self.conn.close()
        self._tmp.cleanup()

    def events(self):
        return [tuple(r) for r in self.conn.execute(
            "SELECT actor, entity, name, field, old_value, new_value FROM settings_events ORDER BY id")]

    def test_logs_only_a_change_unless_always(self):
        # Catches: an unchanged field filling the history, or a value stored as anything but text.
        log_change(self.conn, "t", "setting", "max_parallel", "value", 2, 2)
        log_change(self.conn, "t", "setting", "max_parallel", "value", 2, 3)
        log_change(self.conn, "t", "account", "A", "enabled", True, True, always=True)
        log_change(self.conn, "t", "account", "A", "last_error", "x", None)
        self.assertEqual(self.events(), [("t", "setting", "max_parallel", "value", "2", "3"),
                                         ("t", "account", "A", "enabled", "True", "True"),
                                         ("t", "account", "A", "last_error", "x", None)])


if __name__ == "__main__":
    unittest.main()
