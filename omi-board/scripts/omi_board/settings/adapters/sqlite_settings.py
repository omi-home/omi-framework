"""Settings in board.db (squad_settings) and their history rows."""
from ..domain.settings_rules import DEFAULTS, INT_SETTINGS
from ...shared.adapters.sqlite.connection import transaction
from ...shared.adapters.sqlite.settings_history import log_change

_HISTORY = 20


class SqliteSettings:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def settings_values(self) -> dict:
        values = dict(DEFAULTS)
        for r in self.conn.execute("SELECT key, value FROM squad_settings"):
            values[r["key"]] = int(r["value"]) if r["key"] in INT_SETTINGS else r["value"]
        return values

    def set_setting(self, key: str, value: str, actor: str) -> None:
        old = self.settings_values()[key]
        self.conn.execute("INSERT INTO squad_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET"
                          " value=excluded.value, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (key, value))
        log_change(self.conn, actor, "setting", key, "value", old, value)

    def history(self) -> list[dict]:
        return [{"at": r["created_at"], "actor": r["actor"], "entity": r["entity"], "name": r["name"],
                 "field": r["field"], "old": r["old_value"], "new": r["new_value"]}
                for r in self.conn.execute("SELECT * FROM settings_events ORDER BY id DESC LIMIT ?", (_HISTORY,))]
