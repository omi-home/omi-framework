"""Profiles in board.db (profiles) and their history rows."""
from ..domain.defaults import DEFAULT_PROFILES, PROFILE_KEYS, QUALITY_CONTROL_PROFILE
from ..domain.profile_rules import profile_order
from ...shared.adapters.sqlite.connection import transaction, update_row
from ...shared.adapters.sqlite.settings_history import log_change
from ...shared.domain.errors import BoardError


class SqliteProfiles:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def all_profiles(self) -> list[dict]:
        rows = self.conn.execute("SELECT p.*, a.name AS account FROM profiles p LEFT JOIN accounts a ON a.id = p.account_id"
                                 " ORDER BY p.id").fetchall()
        profiles = [dict(p) for p in [*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE]] if not rows else [{k: r[k] for k in PROFILE_KEYS} for r in rows]
        for p in profiles:
            p["enabled"] = bool(p["enabled"])
        return sorted(profiles, key=profile_order)

    def materialize(self, actor: str) -> None:
        """The first profile write stores the defaults, so adding or editing one does not drop the others."""
        if self.conn.execute("SELECT 1 FROM profiles").fetchone():
            return
        for p in [*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE]:
            self.conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                              " VALUES (?,?,?,?,?,?,?,?)",
                              (p["name"], p["role"], p["harness"], p["model"], p["effort"], p["level"], p["position"],
                               int(p["enabled"])))
            log_change(self.conn, actor, "profile", p["name"], "profile", None, p["role"])

    def profile_row(self, name: str):
        row = self.conn.execute("SELECT * FROM profiles WHERE name=?", (name,)).fetchone()
        if row is None:
            raise BoardError(f"unknown profile '{name}'")
        return row

    def exists(self, name: str) -> bool:
        return self.conn.execute("SELECT 1 FROM profiles WHERE name=?", (name,)).fetchone() is not None

    def group(self, role: str, level: str, without: str | None = None) -> list:
        """A role + level's profiles by position, each with its pinned account's kind and price (None when unpinned)."""
        return [r for r in self.conn.execute(
            "SELECT p.name, a.kind, a.price_input + a.price_output AS price FROM profiles p"
            " LEFT JOIN accounts a ON a.id = p.account_id WHERE p.role=? AND p.level=? ORDER BY p.position, p.id",
            (role, level)) if r["name"] != without]

    def number(self, names: list[str]) -> None:
        for number, name in enumerate(names, start=1):
            self.conn.execute("UPDATE profiles SET position=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"
                              " WHERE name=? AND position IS NOT ?", (number, name, number))

    def insert_profile(self, values: dict) -> None:
        self.conn.execute("INSERT INTO profiles(name, role, harness, model, effort, account_id, level, position,"
                          " off_hours) VALUES (?,?,?,?,?,?,?,?,?)",
                          (values["name"], values["role"], values["harness"], values["model"], values["effort"],
                           values.get("account_id"), values["level"], values["position"],
                           values.get("off_hours")))

    def update_profile(self, row_id: int, **fields) -> None:
        update_row(self.conn, "profiles", row_id, **fields)

    def delete_profile(self, row_id: int) -> None:
        self.conn.execute("DELETE FROM profiles WHERE id=?", (row_id,))

    def log_change(self, actor, name, field, old, new, always=False) -> None:
        log_change(self.conn, actor, "profile", name, field, old, new, always=always)
