"""Quota samples in board.db (account_usage_samples), the account columns a quota read writes (last_error,
usage_retry_after), and what the squad's runs used in a window."""
import sqlite3

from ..domain.samples import WINDOWS, balance_of, known, prune_before, balance_out, sample_out, window_start
from ...shared.adapters.sqlite.connection import transaction, update_row
from ...shared.adapters.sqlite.settings_history import log_change
from ...shared.domain.errors import BoardError


class SqliteQuota:
    board_errors = (sqlite3.OperationalError,)

    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def _account(self, name: str):
        row = self.conn.execute("SELECT * FROM accounts WHERE name=?", (name,)).fetchone()
        if row is None:
            raise BoardError(f"unknown account '{name}'")
        return row

    def store_samples(self, account_id, samples, now, source):
        """Insert the known windows' samples and drop the ones older than KEEP_SAMPLES."""
        for s in known(samples):
            self.conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                              " observed_at, source) VALUES (?,?,?,?,?,?,?)",
                              (account_id, s["window"], s["utilization"], s["resets_at"], s["status"], now, source))
        self.conn.execute("DELETE FROM account_usage_samples WHERE observed_at < ?", (prune_before(now),))
        b = balance_of(samples)
        if b is not None:
            limits = b["limits"]
            self.conn.execute("INSERT INTO account_balance_samples(account_id, amount, unit, balance_limit, money,"
                              " currency, plan, per_minute, concurrent, expires_at, observed_at, source)"
                              " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                              (account_id, b["amount"], b["unit"], b["limit"], b["money"], b["currency"], b["plan"],
                               limits["per_minute"], limits["concurrent"], b["expires_at"], now, source))
        self.conn.execute("DELETE FROM account_balance_samples WHERE observed_at < ?", (prune_before(now),))

    def live_sample(self, account_id, window, now):
        """The newest sample of `window` whose reset is still ahead of `now`, or None."""
        return self.conn.execute("SELECT * FROM account_usage_samples WHERE account_id=? AND window=? AND resets_at > ?"
                                 " ORDER BY observed_at DESC, id DESC LIMIT 1", (account_id, window, now)).fetchone()

    def _newest_balance(self, account_id):
        return self.conn.execute("SELECT * FROM account_balance_samples WHERE account_id=?"
                                 " ORDER BY observed_at DESC, id DESC LIMIT 1", (account_id,)).fetchone()

    def _squad_usage(self, account, since):
        tokens = " + ".join(f"coalesce({c}, 0)" for c in ("input_tokens", "output_tokens", "cache_read_tokens",
                                                           "cache_creation_tokens"))
        r = self.conn.execute(f"SELECT coalesce(sum({tokens}), 0), coalesce(sum(cost_usd), 0) FROM agent_runs"
                              " WHERE account=? AND created_at >= ?", (account, since)).fetchone()
        return {"tokens": r[0], "cost": round(r[1], 6)}

    def usage(self, account_id, account, now):
        """Per window the live sample (else None) and the squad's use since the window started, plus when and from
        where the newest sample came."""
        out = {"squad": {}}
        for window, length in WINDOWS.items():
            r = self.live_sample(account_id, window, now)
            out[window] = None if r is None else sample_out(r)
            out["squad"][window] = None if r is None else self._squad_usage(account, window_start(r["resets_at"], length))
        balance = self._newest_balance(account_id)
        out["balance"] = None if balance is None else {**balance_out(balance), "observed_at": balance["observed_at"],
                                                       "source": balance["source"]}
        newest = self.conn.execute(
            "SELECT observed_at, source FROM (SELECT observed_at, source FROM account_usage_samples WHERE account_id=?"
            " UNION ALL SELECT observed_at, source FROM account_balance_samples WHERE account_id=?)"
            " ORDER BY observed_at DESC LIMIT 1", (account_id, account_id)).fetchone()
        out["observed_at"] = newest["observed_at"] if newest else None
        out["source"] = newest["source"] if newest else None
        return out

    def accounts(self):
        return self.conn.execute("SELECT id, name FROM accounts ORDER BY id").fetchall()

    def enabled_accounts(self):
        """Enabled accounts by id, each with `newest`: the stamp of its newest sample (None without one)."""
        return self.conn.execute("SELECT a.*, (SELECT max(observed_at) FROM (SELECT observed_at FROM"
                                 " account_usage_samples WHERE account_id = a.id UNION ALL SELECT observed_at FROM"
                                 " account_balance_samples WHERE account_id = a.id)) AS newest FROM accounts a"
                                 " WHERE a.enabled ORDER BY a.id").fetchall()

    def balances(self):
        """Per enabled account (by id): {name, min_balance, balance} with its newest balance row, or None."""
        return [{"name": r["name"], "min_balance": r["min_balance"], "balance": self._newest_balance(r["id"])}
                for r in self.conn.execute("SELECT id, name, min_balance FROM accounts WHERE enabled AND quota_source IS NOT NULL ORDER BY id")]

    def set_last_error(self, account, error, actor):
        row = self._account(account)
        update_row(self.conn, "accounts", row["id"], last_error=error)
        log_change(self.conn, actor, "account", account, "last_error", row["last_error"], error)

    def usage_retry_after(self, account):
        return self._account(account)["usage_retry_after"]

    def set_usage_retry_after(self, account, stamp):
        update_row(self.conn, "accounts", self._account(account)["id"], usage_retry_after=stamp)
