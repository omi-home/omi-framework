"""Subscription quota: the one parser of Claude Code's undocumented `rate_limit_event`, usage samples per account,
rests on a hit limit, the current 5-hour and 7-day windows, and the probe that refreshes them.

`record` and `current` run on the caller's connection (the caller owns the transaction). `probe` waits on the
network and a subprocess, so it must get a connection outside any transaction and commits its own writes.
"""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from . import squad_config, store
from .store import BoardError

UTILIZATION_SCALE = 1   # spike S4: `utilization` is a fraction (0.85 = 85 %); 100 if it ever turns into percent
ALLOWED = ("allowed", "allowed_warning")
WINDOWS = {"five_hour": timedelta(hours=5), "seven_day": timedelta(days=7)}
KEEP_SAMPLES = timedelta(days=8)
REST_WITHOUT_RESET = timedelta(hours=1)
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
USAGE_TIMEOUT = 15
USAGE_RETRY_DEFAULT = 3600   # a 429 without a usable Retry-After
PROBE_ARGS = ["-p", "ok", "--model", "haiku", "--output-format", "stream-json", "--verbose"]
PROBE_TIMEOUT = 90
# Auth the host may have set that would beat the account's OAuth token (and bill an API key instead).
_PROBE_ENV_DROP = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")


def _stamp(moment: datetime) -> str:
    return squad_config.utc_stamp(moment.isoformat())


def _parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _epoch(value) -> str | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return _stamp(datetime.fromtimestamp(value, timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def _sample(window, data) -> dict | None:
    if window not in WINDOWS or not isinstance(data, dict) or not isinstance(data.get("status"), str):
        return None
    utilization = data.get("utilization")
    if utilization is None and data["status"] not in ALLOWED:
        utilization = UTILIZATION_SCALE   # a hit limit without a number is a full window
    if not isinstance(utilization, (int, float)) or isinstance(utilization, bool):
        return None
    return {"window": window, "utilization": utilization / UTILIZATION_SCALE, "resets_at": _epoch(data.get("resetsAt")),
            "status": data["status"]}


def parse_event(line: str) -> list[dict]:
    """One sample per window of a `rate_limit_event` stream-json line; [] for any other line. Never raises."""
    try:
        data = json.loads(line)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("type") != "rate_limit_event":
        return []
    info = data.get("rate_limit_info")
    if not isinstance(info, dict):
        return []
    windows = info.get("unifiedWindows")
    pairs = windows.items() if isinstance(windows, dict) else [(info.get("rateLimitType"), info)]
    return [s for s in (_sample(w, d) for w, d in pairs if isinstance(w, str)) if s is not None]


def parse_usage_response(data) -> list[dict]:
    """Samples from a 200 of GET /api/oauth/usage. Spike S5 never saw one (only 429), so no field is known yet."""
    return []


def _store(conn, account, samples: list[dict], actor: str, now: str) -> dict:
    """Insert samples, prune old ones, rest the account on a hit limit until the latest limited window resets."""
    row = squad_config._account(conn, account)
    for s in samples:
        conn.execute("INSERT INTO account_usage_samples(account_id, window, utilization, resets_at, status,"
                     " observed_at) VALUES (?,?,?,?,?,?)",
                     (row["id"], s["window"], s["utilization"], s["resets_at"], s["status"], now))
    conn.execute("DELETE FROM account_usage_samples WHERE observed_at < ?", (_stamp(_parse_stamp(now) - KEEP_SAMPLES),))
    limited = [s for s in samples if s["status"] not in ALLOWED]
    if not limited:
        return {"limited": False, "resets_at": None}
    until = max(s["resets_at"] or _stamp(_parse_stamp(now) + REST_WITHOUT_RESET) for s in limited)
    worst = next(s for s in limited if (s["resets_at"] or until) == until)
    squad_config.rest_account(conn, account, until, f"usage limit: {worst['window']} {worst['status']}", actor)
    return {"limited": True, "resets_at": until}


def record(conn, account: str, line: str, actor: str, now: str) -> dict:
    """Record every `rate_limit_event` in `line` (one or more stream-json lines; others are skipped)."""
    samples = [s for one in str(line).splitlines() for s in parse_event(one)]
    return _store(conn, account, samples, actor, squad_config.utc_stamp(now))


def _sample_out(r) -> dict:
    return {"utilization": r["utilization"], "resets_at": r["resets_at"], "status": r["status"],
            "observed_at": r["observed_at"]}


def current(conn, account: str, now: str) -> dict:
    """Per window the newest sample whose reset is still ahead (else None), when the account was last seen, and
    what the squad's runs on this account used since each current window started (None when it is unknown)."""
    row = squad_config._account(conn, account)
    now = squad_config.utc_stamp(now)
    out = {"squad": {}}
    for window, length in WINDOWS.items():
        r = conn.execute("SELECT * FROM account_usage_samples WHERE account_id=? AND window=? AND resets_at > ?"
                         " ORDER BY observed_at DESC, id DESC LIMIT 1", (row["id"], window, now)).fetchone()
        out[window] = None if r is None else _sample_out(r)
        out["squad"][window] = None if r is None else _squad_usage(conn, account, r["resets_at"], length)
    out["observed_at"] = conn.execute("SELECT max(observed_at) FROM account_usage_samples WHERE account_id=?",
                                      (row["id"],)).fetchone()[0]
    return out


def _squad_usage(conn, account: str, resets_at: str, length: timedelta) -> dict:
    since = _stamp(_parse_stamp(resets_at) - length)
    tokens = " + ".join(f"coalesce({c}, 0)" for c in ("input_tokens", "output_tokens", "cache_read_tokens",
                                                       "cache_creation_tokens"))
    r = conn.execute(f"SELECT coalesce(sum({tokens}), 0), coalesce(sum(cost_usd), 0) FROM agent_runs"
                     " WHERE account=? AND created_at >= ?", (account, since)).fetchone()
    return {"tokens": r[0], "cost": round(r[1], 6)}


def threshold_usage(conn, now: str) -> dict[str, float]:
    """Account → the highest utilization of its current windows (accounts with none are left out: unknown)."""
    usage = {}
    for r in conn.execute("SELECT name FROM accounts ORDER BY id").fetchall():
        values = [s["utilization"] for w, s in current(conn, r["name"], now).items() if w in WINDOWS and s]
        if values:
            usage[r["name"]] = max(values)
    return usage


def _retry_after(headers) -> int:
    value = (headers.get("Retry-After") or "").strip() if headers is not None else ""
    return int(value) if value.isdecimal() else USAGE_RETRY_DEFAULT


def _ask_usage_endpoint(conn, account: str, secret: str, now: str, opener) -> list[dict]:
    """Samples from the usage endpoint, or [] (refused, rate limited, offline, unknown shape). A 429 stores when
    the endpoint may be asked again."""
    request = urllib.request.Request(USAGE_URL, headers={"Authorization": f"Bearer {secret}",
                                                         "anthropic-beta": "oauth-2025-04-20"})
    try:
        with opener(request, timeout=USAGE_TIMEOUT) as response:
            if response.status != 200:
                return []
            return parse_usage_response(json.loads(response.read()))
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry = _stamp(_parse_stamp(now) + timedelta(seconds=_retry_after(exc.headers)))
            with store.transaction(conn):
                store.update_row(conn, "accounts", squad_config._account(conn, account)["id"],
                                 usage_retry_after=retry)
        return []
    except (OSError, ValueError):   # URLError, timeout, bad JSON
        return []


def _run_haiku(secret: str, runner) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k not in _PROBE_ENV_DROP}
    env["CLAUDE_CODE_OAUTH_TOKEN"] = secret
    with tempfile.TemporaryDirectory(prefix="omi-probe-") as folder:
        try:
            done = runner([shutil.which("claude") or "claude", *PROBE_ARGS], cwd=folder, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=PROBE_TIMEOUT)
        except FileNotFoundError:
            raise BoardError("claude CLI not found on PATH") from None
        except subprocess.TimeoutExpired:
            raise BoardError(f"claude probe gave no answer in {PROBE_TIMEOUT} s") from None
    lines = [line for line in (done.stdout or "").splitlines() if parse_event(line)]
    if not lines:
        raise BoardError("no rate_limit_event in the probe output")
    return lines


def probe(conn, root, account: str, actor: str, now: str, runner=None, opener=None) -> dict:
    """Refresh a subscription's quota: the usage endpoint unless its Retry-After is still ahead, else a tiny haiku
    run (`runner`, default subprocess.run; `opener`, default urllib.request.urlopen) whose `rate_limit_event` lines
    are recorded. `conn` must not be in a transaction. `root` is the workspace
    (unused: the run goes in a fresh temp dir outside it, so no workspace config or hook applies)."""
    runner = runner or subprocess.run   # looked up per call, not bound at import: tests patch the module
    opener = opener or urllib.request.urlopen
    now = squad_config.utc_stamp(now)
    row = squad_config._account(conn, account)
    if row["kind"] != "subscription":
        raise BoardError(f"account '{account}' is an api account: only a subscription has a quota to probe")
    secret = squad_config.secret_of(conn, account)
    samples, source = [], "usage"
    if row["usage_retry_after"] is None or row["usage_retry_after"] <= now:
        samples = _ask_usage_endpoint(conn, account, secret, now, opener)
    if samples:
        with store.transaction(conn):
            answer = _store(conn, account, samples, actor, now)
    else:
        source, lines = "haiku", _run_haiku(secret, runner)
        with store.transaction(conn):
            answer = record(conn, account, "\n".join(lines), actor, now)
    return {"account": account, "source": source, **answer, "usage": current(conn, account, now)}
