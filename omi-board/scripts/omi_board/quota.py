"""Subscription quota: usage samples per account (each with its source: a run's event, a read, the usage endpoint),
rests on a hit limit, the current 5-hour and 7-day windows, `refresh` that reads them from the account's provider,
and `due`: the accounts the web server's poller should refresh now.

`record`, `current` and `due` run on the caller's connection (the caller owns the transaction). `refresh` waits on
the network, so it must get a connection outside any transaction and commits its own writes.
"""
from datetime import datetime, timedelta, timezone

from . import harnesses, providers, squad_config
from .shared.adapters.sqlite.connection import transaction, update_row
from .shared.domain.errors import BoardError

KEEP_SAMPLES = timedelta(days=8)
REST_WITHOUT_RESET = timedelta(hours=1)


def _stamp(moment: datetime) -> str:
    return squad_config.utc_stamp(moment.isoformat())


def _parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _store(conn, account, samples: list[dict], actor: str, now: str, source: str = "run") -> dict:
    """Insert the known windows' samples, prune old ones, and on a hit limit (any window) rest the account until
    the latest limited window resets, unless it already rests longer."""
    row = squad_config._account(conn, account)
    for s in (s for s in samples if s["window"] in providers.claude_subscription.WINDOWS):
        conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                     " observed_at, source) VALUES (?,?,?,?,?,?,?)",
                     (row["id"], s["window"], s["utilization"], s["resets_at"], s["status"], now, source))
    conn.execute("DELETE FROM account_usage_samples WHERE observed_at < ?", (_stamp(_parse_stamp(now) - KEEP_SAMPLES),))
    limited = [s for s in samples if s["status"] not in providers.claude_subscription.ALLOWED]
    if not limited:
        return {"limited": False, "resets_at": None}
    default = _stamp(_parse_stamp(now) + REST_WITHOUT_RESET)
    until, worst = max(((s["resets_at"] or default, s) for s in limited), key=lambda pair: pair[0])
    if row["resting_until"] is None or row["resting_until"] <= now or row["resting_until"] < until:
        squad_config.rest_account(conn, account, until, f"usage limit: {worst['window']} {worst['status']}", actor)
    return {"limited": True, "resets_at": until}


def record(conn, account: str, line: str, actor: str, now: str, harness: str = "claudecode") -> dict:
    """Record every quota event of `harness` in `line` (one or more stream-json lines; others are skipped)."""
    if harness not in harnesses.HARNESSES:
        raise BoardError(f"unknown harness '{harness}'")
    samples = [s for one in str(line).splitlines() for s in harnesses.HARNESSES[harness].parse_quota_event(one)]
    return _store(conn, account, samples, actor, squad_config.utc_stamp(now))


def _sample_out(r) -> dict:
    return {"utilization": r["utilization"], "resets_at": r["resets_at"], "status": r["status"],
            "observed_at": r["observed_at"], "source": r["source"]}


def current(conn, account: str, now: str) -> dict:
    """Per window the newest sample whose reset is still ahead (else None), when the account was last seen and the
    source of that newest sample, and what the squad's runs on this account used since each current window started
    (None when it is unknown)."""
    row = squad_config._account(conn, account)
    now = squad_config.utc_stamp(now)
    out = {"squad": {}}
    for window, length in providers.claude_subscription.WINDOWS.items():
        r = _live_sample(conn, row["id"], window, now)
        out[window] = None if r is None else _sample_out(r)
        out["squad"][window] = None if r is None else _squad_usage(conn, account, r["resets_at"], length)
    newest = conn.execute("SELECT observed_at, source FROM account_usage_samples WHERE account_id=?"
                          " ORDER BY observed_at DESC, id DESC LIMIT 1", (row["id"],)).fetchone()
    out["observed_at"] = newest["observed_at"] if newest else None
    out["source"] = newest["source"] if newest else None
    return out


def _live_sample(conn, account_id: int, window: str, now: str):
    """The newest sample of `window` whose reset is still ahead of `now`, or None."""
    return conn.execute("SELECT * FROM account_usage_samples WHERE account_id=? AND window=? AND resets_at > ?"
                        " ORDER BY observed_at DESC, id DESC LIMIT 1", (account_id, window, now)).fetchone()


def _squad_usage(conn, account: str, resets_at: str, length: timedelta) -> dict:
    since = _stamp(_parse_stamp(resets_at) - length)
    tokens = " + ".join(f"coalesce({c}, 0)" for c in ("input_tokens", "output_tokens", "cache_read_tokens",
                                                       "cache_creation_tokens"))
    r = conn.execute(f"SELECT coalesce(sum({tokens}), 0), coalesce(sum(cost_usd), 0) FROM agent_runs"
                     " WHERE account=? AND created_at >= ?", (account, since)).fetchone()
    return {"tokens": r[0], "cost": round(r[1], 6)}


def threshold_usage(conn, now: str) -> dict[str, float]:
    """Account → the highest utilization of its current windows (accounts with none are left out: unknown)."""
    now, usage = squad_config.utc_stamp(now), {}
    for r in conn.execute("SELECT id, name FROM accounts ORDER BY id").fetchall():
        values = [s["utilization"] for s in (_live_sample(conn, r["id"], w, now) for w in providers.claude_subscription.WINDOWS) if s]
        if values:
            usage[r["name"]] = max(values)
    return usage


def _read_of(row):
    """The provider's `read_quota` of an account row, or None when its provider has no active read."""
    provider = providers.PROVIDERS.get(providers.provider_of(row))
    return getattr(provider, "read_quota", None)


def refresh(conn, account: str, actor: str, now: str, opener=None) -> dict:
    """Read an account's quota from its provider now (Claude: the usage endpoint unless its Retry-After is still
    ahead, else one `max_tokens: 0` /v1/messages call read from its rate-limit headers) with `opener` (default
    urllib.request.urlopen). A failed read is raised and stored as the account's `last_error` unless the account
    rests (its error is why); a good one clears a read's error (not a rest's). `conn` must not be in a transaction."""
    import urllib.request
    opener = opener or urllib.request.urlopen   # looked up per call, not bound at import: tests patch the module
    now = squad_config.utc_stamp(now)
    row = squad_config._account(conn, account)
    read = _read_of(row)
    if read is None:
        raise BoardError(f"account '{account}' has no quota read")
    try:
        source, samples = read(conn, account, squad_config.secret_of(conn, account), now, opener)
    except BoardError as exc:
        if not _resting(row, now):   # a resting account keeps why it rests
            with transaction(conn):
                _set_error(conn, account, str(exc), actor)
        raise
    with transaction(conn):
        row = squad_config._account(conn, account)
        if row["last_error"] is not None and not _resting(row, now):
            _set_error(conn, account, None, actor)
        answer = _store(conn, account, samples, actor, now, source)
    return {"account": account, "source": source, **answer, "usage": current(conn, account, now)}


def _resting(row, now: str) -> bool:
    return row["resting_until"] is not None and row["resting_until"] > now


def _set_error(conn, account: str, error: str | None, actor: str) -> None:
    row = squad_config._account(conn, account)
    update_row(conn, "accounts", row["id"], last_error=error)
    squad_config._log(conn, actor, "account", account, "last_error", row["last_error"], error)


def due(conn, now: str, last_try: dict[str, str]) -> list[str]:
    """Enabled accounts with a provider read and a secret, not resting, whose newest sample (if any) and last try (if any) are at
    least `quota_refresh_minutes` old; [] when that setting is 0. `last_try`: account → stamp of the poller's last
    try."""
    minutes = squad_config._settings(conn)["quota_refresh_minutes"]
    if minutes == 0:
        return []
    now = squad_config.utc_stamp(now)
    cutoff = _stamp(_parse_stamp(now) - timedelta(minutes=minutes))
    out = []
    for row in conn.execute("SELECT a.*, (SELECT max(observed_at) FROM account_usage_samples s"
                            " WHERE s.account_id = a.id) AS newest FROM accounts a WHERE a.enabled ORDER BY a.id"):
        if _read_of(row) is None or row["secret"] is None or _resting(row, now):
            continue
        tried = last_try.get(row["name"])
        if (row["newest"] is None or row["newest"] <= cutoff) and (tried is None or squad_config.utc_stamp(tried) <= cutoff):
            out.append(row["name"])
    return out
