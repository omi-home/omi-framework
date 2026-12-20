"""Accounts in board.db (accounts, account_models) and their settings history rows."""
from collections.abc import Callable

from ..domain.account_rules import PRICES
from ...shared.adapters.sqlite.connection import transaction, update_row
from ...shared.adapters.sqlite.settings_history import log_change
from ...shared.domain.errors import BoardError
from ...shared.domain.providers import provider_of


class SqliteAccounts:
    """`read_cost(source)` is the cost of one quota read from that quota source (None: no source, no read)."""

    def __init__(self, conn, read_cost: Callable[[str], str | None]):
        self.conn, self.read_cost = conn, read_cost

    def transaction(self):
        return transaction(self.conn)

    def account(self, name: str):
        row = self.conn.execute("SELECT * FROM accounts WHERE name=?", (name,)).fetchone()
        if row is None:
            raise BoardError(f"unknown account '{name}'")
        return row

    def exists(self, name: str) -> bool:
        return self.conn.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone() is not None

    def all_accounts(self) -> list:
        """Subscriptions by priority, then api accounts by name."""
        return self.conn.execute("SELECT * FROM accounts ORDER BY kind='api', priority, name").fetchall()

    def models(self, account_id: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT model FROM account_models WHERE account_id=? ORDER BY id", (account_id,))]

    def account_dict(self, r) -> dict:
        """An account as shown: never its secret, only the hint; `usage` is filled by the caller."""
        return {"name": r["name"], "kind": r["kind"], "protocol": r["protocol"], "auth_header": r["auth_header"],
                "base_url": r["base_url"], "secret_hint": r["secret_hint"], "has_secret": r["secret"] is not None,
                "fast_model": r["fast_model"], "models": self.models(r["id"]), "priority": r["priority"],
                "enabled": bool(r["enabled"]), "resting_until": r["resting_until"], "last_error": r["last_error"],
                "prices": {p: r[f"price_{p}"] for p in PRICES}, "usage": {},
                "provider": provider_of(r), "quota_source": r["quota_source"], "min_balance": r["min_balance"],
                "quota_url": r["quota_url"], "read_cost": self.read_cost(r["quota_source"])}

    def subscription_accounts(self) -> list:
        """Every enabled subscription by priority (secret or not: the checks and pick filter it themselves)."""
        return self.conn.execute(
            "SELECT * FROM accounts WHERE kind='subscription' AND enabled=1 ORDER BY priority").fetchall()

    def has_accounts(self) -> bool:
        return self.conn.execute("SELECT 1 FROM accounts LIMIT 1").fetchone() is not None

    def subscription_names(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT name FROM accounts WHERE kind='subscription' ORDER BY priority, id")]

    def insert_account(self, name, kind, protocol, auth_header, base_url, secret, secret_hint, priority, prices,
                       enabled, quota_source=None, min_balance=None, quota_url=None) -> int:
        cur = self.conn.execute(
            "INSERT INTO accounts(name, kind, protocol, auth_header, base_url, secret, secret_hint, priority,"
            " price_input, price_output, price_cache_read, price_cache_write, enabled, quota_source, min_balance,"
            " quota_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, kind, protocol, auth_header, base_url, secret, secret_hint, priority,
             *(prices.get(p) for p in PRICES), enabled, quota_source, min_balance, quota_url))
        return cur.lastrowid

    def update_account(self, account_id: int, **fields) -> None:
        update_row(self.conn, "accounts", account_id, **fields)

    def delete_account(self, account_id: int) -> None:
        self.conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))

    def renumber(self, names: list[str]) -> None:
        """Subscription priorities 1..n in the order of `names`; a row already at its number is left alone."""
        for number, name in enumerate(names, start=1):
            self.conn.execute("UPDATE accounts SET priority=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"
                              " WHERE name=? AND priority IS NOT ?", (number, name, number))

    def add_model(self, account_id: int, model: str) -> None:
        self.conn.execute("INSERT INTO account_models(account_id, model) VALUES (?, ?)", (account_id, model))

    def remove_model(self, account_id: int, model: str) -> None:
        self.conn.execute("DELETE FROM account_models WHERE account_id=? AND model=?", (account_id, model))

    def pinned_by(self, account_id: int) -> list[str]:
        """The names of the profiles that pin the account."""
        return [r[0] for r in self.conn.execute(
            "SELECT name FROM profiles WHERE account_id=? ORDER BY id", (account_id,))]

    def sealed_secret(self, name: str) -> bytes:
        row = self.account(name)
        if row["secret"] is None:
            raise BoardError(f"account '{name}' has no secret")
        return row["secret"]

    def log_change(self, actor, name, field, old, new, always=False) -> None:
        log_change(self.conn, actor, "account", name, field, old, new, always=always)
