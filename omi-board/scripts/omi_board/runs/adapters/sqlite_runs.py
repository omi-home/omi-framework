from ..domain.run_fields import TOKEN_COLUMNS
from ...shared.adapters.sqlite.connection import transaction, update_row


class SqliteRuns:
    def __init__(self, conn):
        self.conn = conn

    def transaction(self):
        return transaction(self.conn)

    def insert_run(self, item_id, **fields):
        names = ["item_id", *fields]
        cur = self.conn.execute(
            f"INSERT INTO agent_runs({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            (item_id, *fields.values()))
        return cur.lastrowid

    def run(self, run_id):
        return self.conn.execute("SELECT * FROM agent_runs WHERE id=?", (run_id,)).fetchone()

    def run_of(self, run_id, item_id):
        return self.conn.execute("SELECT 1 FROM agent_runs WHERE id=? AND item_id=?", (run_id, item_id)).fetchone()

    def update_run(self, run_id, **fields):
        update_row(self.conn, "agent_runs", run_id, **fields)

    def account_prices(self, account):
        acc = self.conn.execute(
            "SELECT price_input, price_output, price_cache_read, price_cache_write FROM accounts WHERE name=?",
            (account,)).fetchone()
        return {"input": acc[0], "output": acc[1], "cache_read": acc[2], "cache_write": acc[3]} if acc else None

    def runs_for(self, item_id):
        where, params = ("WHERE r.item_id=?", (item_id,)) if item_id is not None else ("", ())
        return self.conn.execute(
            f"SELECT r.*, i.key FROM agent_runs r JOIN items i ON i.id=r.item_id {where} ORDER BY r.id",
            params).fetchall()

    def totals_row(self, item_id):
        sums = ", ".join(f"coalesce(sum({c}), 0)" for c in (*TOKEN_COLUMNS, "cost_usd"))
        if item_id is not None:
            return self.conn.execute(f"SELECT count(*), {sums} FROM agent_runs r WHERE r.item_id=?",
                                     (item_id,)).fetchone()
        # The whole board keeps the cost and tokens of deleted items, from the record they left.
        live = self.conn.execute(f"SELECT count(*), {sums} FROM agent_runs").fetchone()
        gone = self.conn.execute(f"SELECT coalesce(sum(runs), 0), {sums} FROM deleted_items").fetchone()
        return tuple(a + b for a, b in zip(live, gone))

    def rename_account(self, new_name, name):
        # agent_runs.account holds the name, not the id: keep the run history with the account.
        self.conn.execute("UPDATE agent_runs SET account=? WHERE account=?", (new_name, name))

    def running_counts(self):
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT account, COUNT(*) FROM agent_runs WHERE outcome='running' GROUP BY account")}

    def last_run_by_account(self):
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT account, MAX(created_at) FROM agent_runs GROUP BY account")}
