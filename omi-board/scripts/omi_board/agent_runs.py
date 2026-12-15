"""Agent runs: what each agent session cost, per item and in total, and the skills it used."""
import json

from .entry import wiring
from .items.use_cases.show_item import get_item
from .shared.adapters.sqlite.connection import update_row
from .shared.domain.errors import BoardError


def _ports(conn):
    return wiring.items_ports(conn)


def _item(conn, key):
    return get_item(_ports(conn), key)

COLUMNS = ("slot", "profile", "harness", "model", "effort", "harness_session", "input_tokens", "output_tokens",
           "cache_read_tokens", "cache_creation_tokens", "cost_usd", "duration_ms", "outcome", "account", "skills")
TOKEN_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")


def skills_json(text: str) -> str:
    """`--skills` as stored: a JSON object of skill name -> count (normalised), else BoardError."""
    try:
        value = json.loads(text)
    except ValueError:
        raise BoardError(f"--skills '{text}' is not JSON") from None
    if not isinstance(value, dict) or not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0
                                              for n in value.values()):
        raise BoardError(f"--skills '{text}' must be a JSON object of skill name -> count")
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def add_run(conn, key: str, **fields) -> int:
    item = _item(conn, key)
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"unknown agent_runs fields: {sorted(unknown)}")
    names = ["item_id", *fields]
    cur = conn.execute(f"INSERT INTO agent_runs({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                       (item["id"], *fields.values()))
    if fields.get("outcome") != "running":   # a started run is priced when it finishes
        _price(conn, cur.lastrowid)
    return cur.lastrowid


def start_run(conn, key: str, **fields) -> int:
    """Record a run when it starts; finish_run fills in the rest."""
    return add_run(conn, key, **{**fields, "outcome": "running"})


def finish_run(conn, key: str, run_id: int, **fields) -> None:
    unknown = set(fields) - set(COLUMNS)
    if unknown:
        raise ValueError(f"unknown agent_runs fields: {sorted(unknown)}")
    item = _item(conn, key)
    if not conn.execute("SELECT 1 FROM agent_runs WHERE id=? AND item_id=?", (run_id, item["id"])).fetchone():
        raise BoardError(f"run {run_id} is not a run of {key}")
    update_row(conn, "agent_runs", run_id, **fields)
    _price(conn, run_id)


def _price(conn, run_id: int) -> None:
    """A run with no reported cost gets one from its account's prices (per million tokens); no price leaves None."""
    run = conn.execute("SELECT * FROM agent_runs WHERE id=?", (run_id,)).fetchone()
    if run["cost_usd"] is not None or run["account"] is None or all(run[t] is None for t in TOKEN_COLUMNS):
        return
    acc = conn.execute("SELECT * FROM accounts WHERE name=?", (run["account"],)).fetchone()
    pairs = [(run[t], acc[f"price_{p}"]) for t, p in zip(TOKEN_COLUMNS, ("input", "output", "cache_read", "cache_write"))] if acc else []
    if all(price is None for _, price in pairs):
        return
    cost = sum((tokens or 0) * (price or 0) for tokens, price in pairs) / 1_000_000
    update_row(conn, "agent_runs", run_id, cost_usd=cost)


def _where(conn, key):
    return ("WHERE r.item_id=?", (_item(conn, key)["id"],)) if key else ("", ())


def list_runs(conn, key: str | None) -> list[dict]:
    where, params = _where(conn, key)
    rows = conn.execute(f"SELECT r.*, i.key FROM agent_runs r JOIN items i ON i.id=r.item_id {where} ORDER BY r.id",
                        params)
    return [{"key": r["key"], "at": r["created_at"], "session": r["harness_session"],
             **{c: r[c] for c in COLUMNS if c != "harness_session"},
             "skills": json.loads(r["skills"]) if r["skills"] else None} for r in rows]


def totals(conn, key: str | None) -> dict:
    where, params = _where(conn, key)
    sums = ", ".join(f"coalesce(sum({c}), 0)" for c in (*TOKEN_COLUMNS, "cost_usd"))
    row = conn.execute(f"SELECT count(*), {sums} FROM agent_runs r {where}", params).fetchone()
    data = {"runs": row[0], **dict(zip(TOKEN_COLUMNS, row[1:5]))}
    data["cost_usd"] = round(row[5], 6)   # float sums drift (0.05 + 0.02); a millionth of a dollar is enough
    return data
