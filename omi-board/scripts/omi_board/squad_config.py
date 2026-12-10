"""omi-squad configuration on the board: settings, accounts (sealed secret, protocol, model list), profiles, and
the account a run uses. Writers take `actor` and log one settings_events row per change; callers run them inside
store.transaction(), so the change and its history commit together. A secret is never returned (only by
`secret_of`) nor logged: its event is field `secret` with value NULL or "changed".
"""
from datetime import datetime, timezone

from . import harnesses, providers, quota, secret_box
from .items import LEVELS
from .store import BoardError, update_row

KEEP = object()   # "leave this field as it is" for optional keyword arguments where None means "clear"

DEFAULTS = {"runner": "docker", "base_branch": "develop", "max_parallel": 2, "max_attempts": 2, "quota_threshold": 90,
            "account_pick": "priority", "gate_slots": 2, "quota_refresh_minutes": 10}
PICK_MODES = ("priority", "least_used", "round_robin")
_INT_SETTINGS = {"max_parallel": (1, None), "max_attempts": (1, None), "quota_threshold": (1, 100), "gate_slots": (1, 8),
                 "quota_refresh_minutes": (0, 1440)}
DEFAULT_PROFILES = [
    {"name": "engineer", "role": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
     "account": None, "level": "medium", "position": 1, "enabled": False},
    {"name": "engineer-deep", "role": "engineer", "harness": "claudecode", "model": "opus", "effort": "high",
     "account": None, "level": "high", "position": 1, "enabled": False},
    {"name": "reviewer", "role": "reviewer", "harness": "claudecode", "model": "opus", "effort": "high",
     "account": None, "level": "high", "position": 1, "enabled": False},
    {"name": "reviewer-medium", "role": "reviewer", "harness": "claudecode", "model": "sonnet", "effort": "medium",
     "account": None, "level": "medium", "position": 1, "enabled": False},
    {"name": "engineer-low", "role": "engineer", "harness": "claudecode", "model": "sonnet", "effort": "low",
      "account": None, "level": "low", "position": 1, "enabled": False},
]
PROTOCOLS = ("anthropic-messages", "openai-chat", "openai-responses", "google")
AUTH_HEADERS = ("bearer", "x-api-key")
KINDS = ("subscription", "api")
ROLES = ("engineer", "reviewer", "quality-control-engineer")
REQUIRED_ROLES = ("engineer", "reviewer")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
_PRICES = ("input", "output", "cache_read", "cache_write")
_HISTORY = 20


def _log(conn, actor, entity, name, field, old, new, always=False) -> None:
    if old == new and not always:
        return
    conn.execute("INSERT INTO settings_events(actor, entity, name, field, old_value, new_value) VALUES (?,?,?,?,?,?)",
                 (actor, entity, name, field, None if old is None else str(old), None if new is None else str(new)))


# --- settings ---------------------------------------------------------------------------------------------------

def _settings(conn) -> dict:
    values = dict(DEFAULTS)
    for r in conn.execute("SELECT key, value FROM squad_settings"):
        values[r["key"]] = int(r["value"]) if r["key"] in _INT_SETTINGS else r["value"]
    return values


def set_setting(conn, key: str, value, actor: str) -> None:
    if key not in DEFAULTS:
        raise BoardError(f"unknown setting '{key}': use one of {', '.join(DEFAULTS)}")
    text = str(value).strip()
    if key == "runner" and text != "docker":
        raise BoardError(f"runner '{text}' must be docker")
    if key == "base_branch" and not text:
        raise BoardError("base_branch cannot be empty")
    if key == "account_pick" and text not in PICK_MODES:
        raise BoardError(f"account_pick '{text}' must be one of {', '.join(PICK_MODES)}")
    if key in _INT_SETTINGS:
        low, high = _INT_SETTINGS[key]
        if not text.isdecimal() or int(text) < low or (high is not None and int(text) > high):
            limits = f"{low}..{high}" if high is not None else f"≥ {low}"
            raise BoardError(f"{key} '{text}' must be a whole number {limits}")
        text = str(int(text))
    old = _settings(conn)[key]
    conn.execute("INSERT INTO squad_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET"
                 " value=excluded.value, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (key, text))
    _log(conn, actor, "setting", key, "value", old, text)


# --- accounts ---------------------------------------------------------------------------------------------------

def _account(conn, name: str):
    row = conn.execute("SELECT * FROM accounts WHERE name=?", (name,)).fetchone()
    if row is None:
        raise BoardError(f"unknown account '{name}'")
    return row


def _models(conn, account_id: int) -> list[str]:
    return [r[0] for r in conn.execute("SELECT model FROM account_models WHERE account_id=? ORDER BY id", (account_id,))]


def _account_dict(conn, r) -> dict:
    return {"name": r["name"], "kind": r["kind"], "protocol": r["protocol"], "auth_header": r["auth_header"],
            "base_url": r["base_url"], "secret_hint": r["secret_hint"], "has_secret": r["secret"] is not None,
            "fast_model": r["fast_model"], "models": _models(conn, r["id"]), "priority": r["priority"],
            "enabled": bool(r["enabled"]), "resting_until": r["resting_until"], "last_error": r["last_error"],
            "prices": {p: r[f"price_{p}"] for p in _PRICES}, "usage": {}, **_provider_info(r)}


def _provider_info(r) -> dict:
    provider = providers.provider_of(r)
    module = providers.PROVIDERS.get(provider)
    return {"provider": provider, "read_cost": getattr(module, "READ_COST", None)}


def _accounts(conn) -> list:
    """Subscriptions by priority, then api accounts by name."""
    return conn.execute("SELECT * FROM accounts ORDER BY kind='api', priority, name").fetchall()


def _check_account(kind, protocol, auth_header, base_url, priority) -> str | None:
    """The cross-field rules of an account; returns the auth_header to store (api + anthropic-messages: bearer)."""
    if kind not in KINDS:
        raise BoardError(f"kind '{kind}' must be subscription or api")
    if kind == "subscription":
        if protocol is not None or base_url is not None or auth_header is not None:
            raise BoardError("a subscription account has no protocol, base_url or auth_header")
        return None
    if protocol is None:
        raise BoardError("an api account needs a protocol: " + ", ".join(PROTOCOLS))
    if protocol not in PROTOCOLS:
        raise BoardError(f"protocol '{protocol}' must be one of {', '.join(PROTOCOLS)}")
    if priority is not None:
        raise BoardError("an api account has no priority: it is used only by a profile that pins it")
    if protocol != "anthropic-messages":
        if auth_header is not None:
            raise BoardError(f"auth_header is only for anthropic-messages accounts, not {protocol}")
    else:
        auth_header = auth_header or "bearer"
        if auth_header not in AUTH_HEADERS:
            raise BoardError(f"auth_header '{auth_header}' must be bearer or x-api-key")
    if base_url is None and not (protocol == "anthropic-messages" and auth_header == "x-api-key"):
        raise BoardError(f"an api account with protocol {protocol} needs a base_url"
                         " (only anthropic-messages with x-api-key defaults to api.anthropic.com)")
    return auth_header


def _blank(value):
    return value.strip() or None if isinstance(value, str) else value


def _check_prices(prices) -> dict:
    prices = prices or {}
    unknown = set(prices) - set(_PRICES)
    if unknown:
        raise BoardError(f"unknown price {', '.join(sorted(unknown))}: use {', '.join(_PRICES)}")
    for key, value in prices.items():
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0):
            raise BoardError(f"price {key} must be a number ≥ 0")
    return prices


def clean_secret(secret):
    """A secret without a leading BOM or surrounding whitespace (a Windows pipe adds both); None when blank.
    It goes in an HTTP header, so a character outside latin-1 is refused here, at write time."""
    secret = _blank(secret.lstrip("\ufeff") if isinstance(secret, str) else secret)
    if secret is not None:
        try:
            secret.encode("latin-1")
        except UnicodeEncodeError:
            raise BoardError("secret has a character that cannot go in an HTTP header") from None
    return secret


def _secret_fields(secret) -> dict:
    secret = clean_secret(secret)
    if secret is None:
        return {"secret": None, "secret_hint": None}
    return {"secret": secret_box.seal(secret), "secret_hint": secret_box.hint(secret)}


def _renumber(conn, names: list[str]) -> None:
    for number, name in enumerate(names, start=1):
        conn.execute(f"UPDATE accounts SET priority=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"
                     " WHERE name=? AND priority IS NOT ?", (number, name, number))


def _subscription_names(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM accounts WHERE kind='subscription' ORDER BY priority, id")]


def add_account(conn, name: str, kind: str, actor: str, protocol=None, auth_header=None, base_url=None, secret=None,
                priority=None, prices=None, models=None) -> dict:
    name = (name or "").strip()
    if not name:
        raise BoardError("account name cannot be empty")
    if conn.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
        raise BoardError(f"account '{name}' already exists")
    protocol, auth_header, base_url = _blank(protocol), _blank(auth_header), _blank(base_url)
    secret = clean_secret(secret)
    auth_header = _check_account(kind, protocol, auth_header, base_url, priority if kind == "api" else None)
    prices = _check_prices(prices)
    last = len(_subscription_names(conn)) if kind == "subscription" else None
    models = _clean_models(models or ())
    # A subscription with no models is off until its models are set: an enabled profile needs its model on it.
    enabled = 0 if kind == "subscription" and not models else 1
    cur = conn.execute(
        "INSERT INTO accounts(name, kind, protocol, auth_header, base_url, secret, secret_hint, priority,"
        " price_input, price_output, price_cache_read, price_cache_write, enabled) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (name, kind, protocol, auth_header, base_url, *_secret_fields(secret).values(),
         None if last is None else last + 1, *(prices.get(p) for p in _PRICES), enabled))
    for model in models:
        conn.execute("INSERT INTO account_models(account_id, model) VALUES (?, ?)", (cur.lastrowid, model))
    _log(conn, actor, "account", name, "account", None, kind)
    if secret is not None:
        _log(conn, actor, "account", name, "secret", None, "changed")
    if kind == "subscription" and priority is not None:
        move_account(conn, name, priority, actor)
    _check_profiles(conn)
    return _account_dict(conn, _account(conn, name))


def edit_account(conn, name: str, actor: str, **fields) -> dict:
    allowed = {"secret", "base_url", "protocol", "auth_header", "enabled", "prices", "rename"}
    unknown = set(fields) - allowed
    if unknown:
        raise BoardError(f"cannot edit account field {', '.join(sorted(unknown))}")
    row = _account(conn, name)
    changes = {}
    protocol = _blank(fields["protocol"]) if "protocol" in fields else row["protocol"]
    base_url = _blank(fields["base_url"]) if "base_url" in fields else row["base_url"]
    if "auth_header" in fields:
        auth_header = _blank(fields["auth_header"])
    elif protocol != row["protocol"]:
        auth_header = None   # a new protocol takes its own default
    else:
        auth_header = row["auth_header"]
    auth_header = _check_account(row["kind"], protocol, auth_header, base_url, None)
    for column, value in (("protocol", protocol), ("auth_header", auth_header), ("base_url", base_url)):
        if value != row[column]:
            changes[column] = value
            _log(conn, actor, "account", name, column, row[column], value)
    if "enabled" in fields:
        enabled = 1 if fields["enabled"] else 0
        if enabled != row["enabled"]:
            changes["enabled"] = enabled
            _log(conn, actor, "account", name, "enabled", bool(row["enabled"]), bool(enabled))
    for key, value in _check_prices(fields.get("prices")).items():
        if value != row[f"price_{key}"]:
            changes[f"price_{key}"] = value
            _log(conn, actor, "account", name, f"price_{key}", row[f"price_{key}"], value)
    if "secret" in fields:
        changes.update(_secret_fields(fields["secret"]))
        # A replaced secret logs "changed" -> "changed": the row is the history, the values never hold the secret.
        _log(conn, actor, "account", name, "secret", "changed" if row["secret"] is not None else None,
             None if changes["secret"] is None else "changed", always=changes["secret"] is not None)
    new_name = name
    if fields.get("rename") is not None and fields["rename"].strip() != name:
        new_name = fields["rename"].strip()
        if not new_name:
            raise BoardError("account name cannot be empty")
        if conn.execute("SELECT 1 FROM accounts WHERE name=?", (new_name,)).fetchone():
            raise BoardError(f"account '{new_name}' already exists")
        changes["name"] = new_name
        _log(conn, actor, "account", name, "name", name, new_name)
        # agent_runs.account holds the name, not the id: keep the run history with the account.
        conn.execute("UPDATE agent_runs SET account=? WHERE account=?", (new_name, name))
    update_row(conn, "accounts", row["id"], **changes)
    _check_profiles(conn)
    return _account_dict(conn, _account(conn, new_name))


def remove_account(conn, name: str, actor: str) -> None:
    row = _account(conn, name)
    pinned = [r[0] for r in conn.execute("SELECT name FROM profiles WHERE account_id=? ORDER BY id", (row["id"],))]
    if pinned:
        raise BoardError(f"account '{name}' is pinned by profile {', '.join(pinned)}: unpin or remove it first")
    conn.execute("DELETE FROM accounts WHERE id=?", (row["id"],))   # models and usage samples cascade
    _log(conn, actor, "account", name, "account", row["kind"], None)
    if row["kind"] == "subscription":
        _renumber(conn, _subscription_names(conn))
    _check_profiles(conn)


def move_account(conn, name: str, priority, actor: str) -> None:
    row = _account(conn, name)
    if row["kind"] != "subscription":
        raise BoardError(f"account '{name}' is an api account: only subscriptions have a priority")
    if isinstance(priority, bool) or not str(priority).strip().isdecimal() or int(priority) < 1:
        raise BoardError(f"priority '{priority}' must be a whole number ≥ 1")
    names = [n for n in _subscription_names(conn) if n != name]
    position = min(int(priority), len(names) + 1)
    names.insert(position - 1, name)
    _renumber(conn, names)
    _log(conn, actor, "account", name, "priority", row["priority"], position)


def utc_stamp(value: str) -> str:
    """An ISO-8601 time with a timezone ("Z" or an offset) in the board stamp format (store.NOW_SQL,
    `YYYY-MM-DDTHH:MM:SS.mmmZ`), so stored rest times and `now` compare correctly as text."""
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError as exc:
        raise BoardError(f"time '{value}' is not ISO-8601 (e.g. 2026-12-07T12:00:00Z)") from exc
    if parsed.tzinfo is None:
        raise BoardError(f"time '{value}' needs a timezone (Z or +hh:mm)")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{parsed.microsecond // 1000:03d}Z"


def rest_account(conn, name: str, until: str | None, error: str | None, actor: str) -> None:
    row = _account(conn, name)
    until = None if until is None else utc_stamp(until)
    update_row(conn, "accounts", row["id"], resting_until=until, last_error=error)
    _log(conn, actor, "account", name, "resting_until", row["resting_until"], until)
    _log(conn, actor, "account", name, "last_error", row["last_error"], error)


def secret_of(conn, name: str) -> str:
    row = _account(conn, name)
    if row["secret"] is None:
        raise BoardError(f"account '{name}' has no secret")
    return secret_box.open_(row["secret"])


def _clean_models(models) -> list[str]:
    out = []
    for model in models:
        model = (model or "").strip()
        if not model:
            raise BoardError("a model name cannot be empty")
        if model not in out:
            out.append(model)
    return out


def set_models(conn, name: str, actor: str, add=(), remove=(), fast=KEEP) -> dict:
    row = _account(conn, name)
    current = _models(conn, row["id"])
    for model in _clean_models(remove):
        if model not in current:
            raise BoardError(f"account '{name}' has no model '{model}'")
        conn.execute("DELETE FROM account_models WHERE account_id=? AND model=?", (row["id"], model))
        current.remove(model)
        _log(conn, actor, "account", name, "model", model, None)
    for model in _clean_models(add):
        if model not in current:
            conn.execute("INSERT INTO account_models(account_id, model) VALUES (?, ?)", (row["id"], model))
            current.append(model)
            _log(conn, actor, "account", name, "model", None, model)
    new_fast = row["fast_model"] if fast is KEEP else _blank(fast)
    if new_fast is not None and new_fast not in current:
        if fast is KEEP:
            new_fast = None   # its model was removed
        else:
            raise BoardError(f"fast model '{new_fast}' is not in account '{name}' models: {', '.join(current)}")
    if new_fast != row["fast_model"]:
        update_row(conn, "accounts", row["id"], fast_model=new_fast)
        _log(conn, actor, "account", name, "fast_model", row["fast_model"], new_fast)
    _check_profiles(conn)
    return _account_dict(conn, _account(conn, name))


# --- profiles ---------------------------------------------------------------------------------------------------

_PROFILE_KEYS = ("name", "role", "harness", "model", "effort", "account", "level", "position", "enabled")


def _profile_order(p) -> tuple:
    """Levels high, medium, low; engineers before reviewers; then position (1 = tried first)."""
    return -LEVELS.index(p["level"]), ROLES.index(p["role"]), p["position"]


def _profiles(conn) -> list[dict]:
    rows = conn.execute("SELECT p.*, a.name AS account FROM profiles p LEFT JOIN accounts a ON a.id = p.account_id"
                        " ORDER BY p.id").fetchall()
    profiles = [dict(p) for p in DEFAULT_PROFILES] if not rows else [{k: r[k] for k in _PROFILE_KEYS} for r in rows]
    if not rows:
        return sorted(profiles, key=_profile_order)
    if not any(p["role"] == "quality-control-engineer" for p in profiles):
        profiles.append({"name": "quality-control-engineer", "role": "quality-control-engineer", "harness": "claudecode",
                         "model": "opus", "effort": "high", "account": None, "level": "high", "position": 1,
                         "enabled": False})
    for p in profiles:
        p["enabled"] = bool(p["enabled"])
    return sorted(profiles, key=_profile_order)


def _materialize(conn, actor: str) -> None:
    """The first profile write stores the defaults, so adding or editing one does not drop the others."""
    if conn.execute("SELECT 1 FROM profiles").fetchone():
        return
    for p in DEFAULT_PROFILES:
        conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (p["name"], p["role"], p["harness"], p["model"], p["effort"], p["level"], p["position"],
                      int(p["enabled"])))
        _log(conn, actor, "profile", p["name"], "profile", None, p["role"])
    conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                 " VALUES ('quality-control-engineer','quality-control-engineer','claudecode','opus','high','high',1,0)")


def _profile_row(conn, name: str):
    row = conn.execute("SELECT * FROM profiles WHERE name=?", (name,)).fetchone()
    if row is None:
        raise BoardError(f"unknown profile '{name}'")
    return row


def _group(conn, role: str, level: str, without: str | None = None) -> list:
    """A role + level's profiles by position, each with its pinned account's kind and price (None when unpinned)."""
    return [r for r in conn.execute(
        "SELECT p.name, a.kind, a.price_input + a.price_output AS price FROM profiles p"
        " LEFT JOIN accounts a ON a.id = p.account_id WHERE p.role=? AND p.level=? ORDER BY p.position, p.id",
        (role, level)) if r["name"] != without]


def _number_profiles(conn, names: list[str]) -> None:
    for number, name in enumerate(names, start=1):
        conn.execute("UPDATE profiles SET position=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"
                     " WHERE name=? AND position IS NOT ?", (number, name, number))


def _default_position(conn, role: str, level: str, account: str | None, without: str | None = None) -> int:
    """Where a new profile goes in its role + level: after the last subscription-backed one (unpinned or pinned to
    a subscription) when it is one, else among the API-pinned ones after it by price_input + price_output
    ascending, an unknown price last (after equal prices: the newer goes second)."""
    group = _group(conn, role, level, without)
    after_subs = max((i + 1 for i, r in enumerate(group) if r["kind"] in (None, "subscription")), default=0)
    pinned = None if account is None else _account(conn, account)
    if pinned is None or pinned["kind"] == "subscription":
        return after_subs + 1
    if pinned["price_input"] is None or pinned["price_output"] is None:
        return len(group) + 1
    price = pinned["price_input"] + pinned["price_output"]
    for i in range(after_subs, len(group)):
        if group[i]["price"] is None or group[i]["price"] > price:
            return i + 1
    return len(group) + 1


def _place(conn, name: str, role: str, level: str, position: int) -> int:
    """Put profile `name` at `position` (clamped to its group) inside role + level; the others shift. Returns it."""
    names = [r["name"] for r in _group(conn, role, level, without=name)]
    position = min(position, len(names) + 1)
    names.insert(position - 1, name)
    _number_profiles(conn, names)
    return position


def _usable_by(account, harness: str) -> bool:
    return providers.provider_of(account) in harnesses.HARNESSES[harness].ACCOUNTS


def _check_profile_shape(p: dict) -> None:
    """A profile's own fields: role, level, effort, harness, model, and the pin rule for a harness with no subscription."""
    name = p["name"]
    if p["role"] not in ROLES:
        raise BoardError(f"profile {name}: role '{p['role']} must be one of {', '.join(ROLES)}")
    if p["level"] not in LEVELS:
        raise BoardError(f"profile {name}: level '{p['level']}' must be low, medium or high")
    if p["effort"] not in EFFORTS:
        raise BoardError(f"profile {name}: effort '{p['effort']}' must be one of {', '.join(EFFORTS)}")
    if p["harness"] not in harnesses.HARNESSES:
        raise BoardError(f"profile {name}: unknown harness '{p['harness']}': use {', '.join(harnesses.HARNESSES)}")
    if not (p["model"] or "").strip():
        raise BoardError(f"profile {name}: model cannot be empty")
    if p["account"] is None and not any(a in providers.PROVIDERS for a in harnesses.HARNESSES[p["harness"]].ACCOUNTS):
        raise BoardError(f"profile {name}: harness {p['harness']} runs no subscription: it must pin an account")


def _check_profile(conn, p: dict) -> None:
    """A profile's shape, then its pin and model against the current accounts; the error names the profile and cause."""
    _check_profile_shape(p)
    name = p["name"]
    if p["account"] is not None:
        account = _account(conn, p["account"])
        if not _usable_by(account, p["harness"]):
            what = "a subscription" if account["kind"] == "subscription" else f"protocol {account['protocol']}"
            raise BoardError(f"profile {name}: harness {p['harness']} cannot use account '{account['name']}'"
                             f" ({what})")
        if p["model"] not in _models(conn, account["id"]):
            raise BoardError(f"profile {name}: model '{p['model']}' is not in account '{account['name']}' models")
        return
    for account in conn.execute("SELECT * FROM accounts WHERE kind='subscription' AND enabled=1 ORDER BY priority"):
        if p["model"] not in _models(conn, account["id"]):
            raise BoardError(f"profile {name}: model '{p['model']}' is not in subscription '{account['name']}'"
                             " models (an unpinned profile's model must be on every enabled subscription)")


def _check_profiles(conn) -> None:
    profiles = _profiles(conn)
    for p in profiles:
        if p["role"] == "quality-control-engineer":
            continue
        if p["enabled"]:   # an off profile's model and pin are checked when it is turned on
            _check_profile(conn, p)
        else:
            _check_profile_shape(p)
    for role in REQUIRED_ROLES:
        if not any(p["role"] == role for p in profiles):
            raise BoardError(f"omi-squad needs at least one {role} profile")


def _profile(conn, name: str) -> dict:
    return next(p for p in _profiles(conn) if p["name"] == name)


def add_profile(conn, name: str, role: str, model: str, effort: str, actor: str, harness: str = "claudecode",
                account: str | None = None, level: str = "medium") -> dict:
    name = (name or "").strip()
    if not name:
        raise BoardError("profile name cannot be empty")
    _materialize(conn, actor)
    if conn.execute("SELECT 1 FROM profiles WHERE name=?", (name,)).fetchone():
        raise BoardError(f"profile '{name}' already exists")
    p = {"name": name, "role": role, "harness": harness, "model": (model or "").strip(), "effort": effort,
         "account": _blank(account), "level": level}
    _check_profile(conn, p)
    account_id = _account(conn, p["account"])["id"] if p["account"] else None
    position = _default_position(conn, role, level, p["account"])
    conn.execute("INSERT INTO profiles(name, role, harness, model, effort, account_id, level, position)"
                 " VALUES (?,?,?,?,?,?,?,?)", (name, role, harness, p["model"], effort, account_id, level, position))
    _place(conn, name, role, level, position)
    _log(conn, actor, "profile", name, "profile", None, role)
    return _profile(conn, name)


def edit_profile(conn, name: str, actor: str, **fields) -> dict:
    allowed = {"role", "harness", "model", "effort", "account", "rename", "level", "enabled"}
    unknown = set(fields) - allowed
    if unknown:
        raise BoardError(f"cannot edit profile field {', '.join(sorted(unknown))}")
    _materialize(conn, actor)
    row = _profile_row(conn, name)
    old = _profile(conn, name)
    new = dict(old)
    for key in ("role", "harness", "model", "effort", "level"):
        if key in fields:
            new[key] = (fields[key] or "").strip()
    if "account" in fields:
        new["account"] = _blank(fields["account"])
    if "enabled" in fields:
        new["enabled"] = bool(fields["enabled"])
    if fields.get("rename") is not None and fields["rename"].strip() != name:
        new["name"] = fields["rename"].strip()
        if not new["name"]:
            raise BoardError("profile name cannot be empty")
        if conn.execute("SELECT 1 FROM profiles WHERE name=?", (new["name"],)).fetchone():
            raise BoardError(f"profile '{new['name']}' already exists")
    if new["enabled"]:
        _check_profile(conn, new)
    else:
        _check_profile_shape(new)
    changes = {k: new[k] for k in ("role", "harness", "model", "effort", "level") if new[k] != old[k]}
    if new["enabled"] != old["enabled"]:
        changes["enabled"] = int(new["enabled"])
    if new["account"] != old["account"]:
        changes["account_id"] = _account(conn, new["account"])["id"] if new["account"] else None
    if new["name"] != name:
        changes["name"] = new["name"]
    update_row(conn, "profiles", row["id"], **changes)
    if (new["role"], new["level"]) != (old["role"], old["level"]):   # it joins its new group at the default place
        _number_profiles(conn, [r["name"] for r in _group(conn, old["role"], old["level"], without=new["name"])])
        position = _default_position(conn, new["role"], new["level"], new["account"], without=new["name"])
        _place(conn, new["name"], new["role"], new["level"], position)
    new = _profile(conn, new["name"])
    for key in ("role", "harness", "model", "effort", "account", "level", "position", "enabled", "name"):
        _log(conn, actor, "profile", name, key, old[key], new[key])
    _check_profiles(conn)
    return new


def move_profile(conn, name: str, position, actor: str) -> dict:
    """Move a profile to `position` (1-based) inside its role + level; the others shift."""
    _materialize(conn, actor)
    row = _profile_row(conn, name)
    if isinstance(position, bool) or not str(position).strip().isdecimal() or int(position) < 1:
        raise BoardError(f"position '{position}' must be a whole number ≥ 1")
    new = _place(conn, name, row["role"], row["level"], int(position))
    _log(conn, actor, "profile", name, "position", row["position"], new)
    return _profile(conn, name)


def remove_profile(conn, name: str, actor: str) -> None:
    _materialize(conn, actor)
    row = _profile_row(conn, name)
    conn.execute("DELETE FROM profiles WHERE id=?", (row["id"],))
    _number_profiles(conn, [r["name"] for r in _group(conn, row["role"], row["level"])])
    _log(conn, actor, "profile", name, "profile", row["role"], None)
    _check_profiles(conn)


# --- read ------------------------------------------------------------------------------------------------------

def show(conn, now: str) -> dict:
    """The whole squad configuration, never a secret; each account's `usage` is quota.current at `now`."""
    history = [{"at": r["created_at"], "actor": r["actor"], "entity": r["entity"], "name": r["name"],
                "field": r["field"], "old": r["old_value"], "new": r["new_value"]}
               for r in conn.execute("SELECT * FROM settings_events ORDER BY id DESC LIMIT ?", (_HISTORY,))]
    accounts = [{**_account_dict(conn, r), "usage": quota.current(conn, r["name"], now)} for r in _accounts(conn)]
    return {"settings": _settings(conn), "accounts": accounts, "profiles": _profiles(conn), "history": history,
            "harnesses": harnesses.describe(), "subscriptions": providers.subscriptions()}


def _resting(account, now: str) -> bool:
    # Both sides are utc_stamp strings (rest_account and pick normalise them), so text order is time order.
    return account["resting_until"] is not None and account["resting_until"] > now


def _answer(p: dict, account) -> dict:
    return {"profile": p["name"], "role": p["role"], "harness": p["harness"], "model": p["model"],
            "effort": p["effort"], "account": account["name"], "kind": account["kind"],
            "protocol": account["protocol"], "auth_header": account["auth_header"], "base_url": account["base_url"],
            "fast_model": account["fast_model"], "level": p["level"]}


def _ready_subscriptions(conn, now: str) -> list:
    return [a for a in conn.execute("SELECT * FROM accounts WHERE kind='subscription' AND enabled=1"
                                    " AND secret IS NOT NULL ORDER BY priority") if not _resting(a, now)]


def _below(conn, threshold_usage):
    """Whether an account is below quota_threshold: unknown usage and api accounts count as below."""
    threshold = _settings(conn)["quota_threshold"]
    usage = threshold_usage or {}
    return lambda a: (a["kind"] != "subscription" or threshold >= 100 or usage.get(a["name"]) is None
                      or usage[a["name"]] < threshold / 100)


def _order(conn, candidates: list, threshold_usage: dict | None, now: str) -> list:
    """Candidates (profile, account) in today's order → pick order: below quota_threshold first, then (every mode
    except priority) subscriptions before API accounts, then the account_pick mode key (least_used: running runs,
    then usage; round_robin: oldest last run), then today's order. `now` is reserved for time-based modes."""
    # shortcut: two picks that start close together can still get the same account under least_used/round_robin
    # until the first one's run row is written (now right after the pick). Upgrade: a pick-time reservation.
    mode = _settings(conn)["account_pick"]
    below, usage = _below(conn, threshold_usage), threshold_usage or {}
    if mode == "priority":
        return sorted(candidates, key=lambda c: not below(c[1]))
    if mode == "least_used":
        running = {r[0]: r[1] for r in conn.execute(
            "SELECT account, COUNT(*) FROM agent_runs WHERE outcome='running' GROUP BY account")}
        mode_key = lambda a: (running.get(a["name"], 0), usage.get(a["name"]) or 0.0)
    else:
        last = {r[0]: r[1] for r in conn.execute("SELECT account, MAX(created_at) FROM agent_runs GROUP BY account")}
        mode_key = lambda a: (last.get(a["name"]) or "",)
    return sorted(candidates, key=lambda c: (not below(c[1]), c[1]["kind"] != "subscription", *mode_key(c[1])))


def pick(conn, profile: str, now: str, threshold_usage: dict[str, float] | None = None) -> dict:
    """The account a run of `profile` uses now. Pinned → that account. Unpinned → the first ready enabled
    subscription with a secret, ordered by account_pick (_order), skipping those at or above quota_threshold while
    one is below (unknown usage counts as below). Nothing ready → BoardError("quota: ...")."""
    p = next((p for p in _profiles(conn) if p["name"] == profile), None)
    if p is None:
        raise BoardError(f"unknown profile '{profile}'")
    if not p["enabled"]:
        raise BoardError(f"profile {profile} is off")
    now = utc_stamp(now)
    if p["account"] is not None:
        account = _account(conn, p["account"])
        if not account["enabled"]:
            raise BoardError(f"quota: account '{account['name']}' pinned by profile {profile} is turned off")
        if account["secret"] is None:
            raise BoardError(f"account '{account['name']}' pinned by profile {profile} has no secret")
        if _resting(account, now):
            raise BoardError(f"quota: {account['name']} resting until {account['resting_until']}")
    else:
        candidates = conn.execute("SELECT * FROM accounts WHERE kind='subscription' AND enabled=1"
                                  " AND secret IS NOT NULL ORDER BY priority").fetchall()
        if not candidates:
            raise BoardError("quota: no enabled subscription with a secret")
        ready = [a for a in candidates if not _resting(a, now)]
        if not ready:
            earliest = min(a["resting_until"] for a in candidates)
            raise BoardError(f"quota: every subscription resting until {earliest}")
        account = _order(conn, [(p, a) for a in ready], threshold_usage, now)[0][1]
    return _answer(p, account)


def pick_for(conn, role: str, level: str, now: str, threshold_usage: dict[str, float] | None = None) -> dict:
    """The profile and account a `role` run of a `level` task uses now: the profiles of role + level by position,
    the first that can run on an account below quota_threshold; when none is below, the first that can run at all;
    accounts ordered by account_pick (_order).
    None → BoardError("quota: no <role> profile of level <level> can run; <name>: <why>; ...")."""
    if role not in ROLES:
        raise BoardError(f"role '{role}' must be one of {', '.join(ROLES)}")
    if level not in LEVELS:
        raise BoardError(f"level '{level}' must be low, medium or high")
    now = utc_stamp(now)
    subscriptions = _ready_subscriptions(conn, now)
    runnable, why = [], []   # (profile, accounts it can run on, in order)
    for p in (p for p in _profiles(conn) if (p["role"], p["level"]) == (role, level)):
        if not p["enabled"]:
            accounts, reason = [], "off"
        elif p["account"] is None:
            accounts, reason = subscriptions, "no subscription ready"
        else:
            account = _account(conn, p["account"])
            reason = ("account off" if not account["enabled"] else "no secret" if account["secret"] is None
                      else f"resting until {account['resting_until']}" if _resting(account, now) else None)
            accounts = [] if reason else [account]
        if accounts:
            runnable.append((p, accounts))
        else:
            why.append(f"; {p['name']}: {reason}")
    if candidates := _order(conn, [(p, a) for p, accounts in runnable for a in accounts], threshold_usage, now):
        return _answer(*candidates[0])
    raise BoardError(f"quota: no {role} profile of level {level} can run" + "".join(why))
