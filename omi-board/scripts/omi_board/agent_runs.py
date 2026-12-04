"""Agent runs: what each agent session cost, per item and in total."""
from .items import get_item

COLUMNS = ("slot", "profile", "harness", "model", "effort", "harness_session", "input_tokens", "output_tokens",
           "cache_read_tokens", "cache_creation_tokens", "cost_usd", "duration_ms", "outcome")
TOKEN_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")


def add_run(conn, key: str, **fields) -> int:
    item = get_item(conn, key)
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"unknown agent_runs fields: {sorted(unknown)}")
    names = ["item_id", *fields]
    cur = conn.execute(f"INSERT INTO agent_runs({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                       (item["id"], *fields.values()))
    return cur.lastrowid


def _where(conn, key):
    return ("WHERE r.item_id=?", (get_item(conn, key)["id"],)) if key else ("", ())


def list_runs(conn, key: str | None) -> list[dict]:
    where, params = _where(conn, key)
    rows = conn.execute(f"SELECT r.*, i.key FROM agent_runs r JOIN items i ON i.id=r.item_id {where} ORDER BY r.id",
                        params)
    return [{"key": r["key"], "at": r["created_at"], "session": r["harness_session"],
             **{c: r[c] for c in COLUMNS if c != "harness_session"}} for r in rows]


def totals(conn, key: str | None) -> dict:
    where, params = _where(conn, key)
    sums = ", ".join(f"coalesce(sum({c}), 0)" for c in (*TOKEN_COLUMNS, "cost_usd"))
    row = conn.execute(f"SELECT count(*), {sums} FROM agent_runs r {where}", params).fetchone()
    data = {"runs": row[0], **dict(zip(TOKEN_COLUMNS, row[1:5]))}
    data["cost_usd"] = round(row[5], 6)   # float sums drift (0.05 + 0.02); a millionth of a dollar is enough
    return data
