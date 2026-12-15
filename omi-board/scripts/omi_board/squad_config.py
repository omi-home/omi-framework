"""omi-squad configuration on the board: settings, profiles, and the account a run uses (accounts live in the
`accounts` feature). Writers take `actor` and log one settings_events row per change; callers run them inside
transaction(), so the change and its history commit together. Profile checks that name an account go through
`accounts_ports`; `show` fills each account with quota.current at `now`.
"""
from .accounts.domain.account_rules import blank as _blank, usable_by as _usable_by
from .entry import wiring
from .items.domain.catalog import LEVELS
from .quota.adapters.readers import PROVIDERS
from .quota.use_cases.current import current
from .shared.adapters.sqlite.connection import update_row
from .shared.adapters.sqlite.settings_history import _HISTORY, log_change
from .shared.domain.errors import BoardError
from .shared.domain.harnesses import HARNESSES, describe
from .shared.domain.providers import subscriptions
from .shared.domain.stamps import utc_stamp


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
QUALITY_CONTROL_PROFILE = {"name": "quality-control-engineer", "role": "quality-control-engineer",
                          "harness": "claudecode", "model": "opus", "effort": "high", "account": None,
                          "level": "high", "position": 1, "enabled": False}
ROLES = ("engineer", "reviewer", "quality-control-engineer")
REQUIRED_ROLES = ("engineer", "reviewer")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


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
    log_change(conn, actor, "setting", key, "value", old, text)


# --- profiles ---------------------------------------------------------------------------------------------------

_PROFILE_KEYS = ("name", "role", "harness", "model", "effort", "account", "level", "position", "enabled")


def _profile_order(p) -> tuple:
    """Levels high, medium, low; engineers before reviewers; then position (1 = tried first)."""
    return -LEVELS.index(p["level"]), ROLES.index(p["role"]), p["position"]


def _profiles(conn) -> list[dict]:
    rows = conn.execute("SELECT p.*, a.name AS account FROM profiles p LEFT JOIN accounts a ON a.id = p.account_id"
                        " ORDER BY p.id").fetchall()
    profiles = [dict(p) for p in [*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE]] if not rows else [{k: r[k] for k in _PROFILE_KEYS} for r in rows]
    for p in profiles:
        p["enabled"] = bool(p["enabled"])
    return sorted(profiles, key=_profile_order)


def _materialize(conn, actor: str) -> None:
    """The first profile write stores the defaults, so adding or editing one does not drop the others."""
    if conn.execute("SELECT 1 FROM profiles").fetchone():
        return
    for p in [*DEFAULT_PROFILES, QUALITY_CONTROL_PROFILE]:
        conn.execute("INSERT INTO profiles(name, role, harness, model, effort, level, position, enabled)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (p["name"], p["role"], p["harness"], p["model"], p["effort"], p["level"], p["position"],
                      int(p["enabled"])))
        log_change(conn, actor, "profile", p["name"], "profile", None, p["role"])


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
    pinned = None if account is None else wiring.accounts_ports(conn).accounts.account(account)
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


def _check_profile_shape(p: dict) -> None:
    """A profile's own fields: role, level, effort, harness, model, and the pin rule for a harness with no subscription."""
    name = p["name"]
    if p["role"] not in ROLES:
        raise BoardError(f"profile {name}: role '{p['role']}' must be one of {', '.join(ROLES)}")
    if p["level"] not in LEVELS:
        raise BoardError(f"profile {name}: level '{p['level']}' must be low, medium or high")
    if p["effort"] not in EFFORTS:
        raise BoardError(f"profile {name}: effort '{p['effort']}' must be one of {', '.join(EFFORTS)}")
    if p["harness"] not in HARNESSES:
        raise BoardError(f"profile {name}: unknown harness '{p['harness']}': use {', '.join(HARNESSES)}")
    if not (p["model"] or "").strip():
        raise BoardError(f"profile {name}: model cannot be empty")
    if p["account"] is None and not any(a in PROVIDERS for a in HARNESSES[p["harness"]].ACCOUNTS):
        raise BoardError(f"profile {name}: harness {p['harness']} runs no subscription: it must pin an account")


def _check_profile(conn, p: dict) -> None:
    """A profile's shape, then its pin and model against the current accounts; the error names the profile and cause."""
    _check_profile_shape(p)
    name = p["name"]
    if p["account"] is not None:
        account = wiring.accounts_ports(conn).accounts.account(p["account"])
        if not _usable_by(account, p["harness"]):
            what = "a subscription" if account["kind"] == "subscription" else f"protocol {account['protocol']}"
            raise BoardError(f"profile {name}: harness {p['harness']} cannot use account '{account['name']}'"
                             f" ({what})")
        if p["model"] not in wiring.accounts_ports(conn).accounts.models(account["id"]):
            raise BoardError(f"profile {name}: model '{p['model']}' is not in account '{account['name']}' models")
        return
    for account in conn.execute("SELECT * FROM accounts WHERE kind='subscription' AND enabled=1 ORDER BY priority"):
        if p["model"] not in wiring.accounts_ports(conn).accounts.models(account["id"]):
            raise BoardError(f"profile {name}: model '{p['model']}' is not in subscription '{account['name']}'"
                             " models (an unpinned profile's model must be on every enabled subscription)")


def _check_profiles(conn) -> None:
    profiles = _profiles(conn)
    for p in profiles:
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
    account_id = wiring.accounts_ports(conn).accounts.account(p["account"])["id"] if p["account"] else None
    position = _default_position(conn, role, level, p["account"])
    conn.execute("INSERT INTO profiles(name, role, harness, model, effort, account_id, level, position)"
                 " VALUES (?,?,?,?,?,?,?,?)", (name, role, harness, p["model"], effort, account_id, level, position))
    _place(conn, name, role, level, position)
    log_change(conn, actor, "profile", name, "profile", None, role)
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
        changes["account_id"] = wiring.accounts_ports(conn).accounts.account(new["account"])["id"] if new["account"] else None
    if new["name"] != name:
        changes["name"] = new["name"]
    update_row(conn, "profiles", row["id"], **changes)
    if (new["role"], new["level"]) != (old["role"], old["level"]):   # it joins its new group at the default place
        _number_profiles(conn, [r["name"] for r in _group(conn, old["role"], old["level"], without=new["name"])])
        position = _default_position(conn, new["role"], new["level"], new["account"], without=new["name"])
        _place(conn, new["name"], new["role"], new["level"], position)
    new = _profile(conn, new["name"])
    for key in ("role", "harness", "model", "effort", "account", "level", "position", "enabled", "name"):
        log_change(conn, actor, "profile", name, key, old[key], new[key])
    _check_profiles(conn)
    return new


def move_profile(conn, name: str, position, actor: str) -> dict:
    """Move a profile to `position` (1-based) inside its role + level; the others shift."""
    _materialize(conn, actor)
    row = _profile_row(conn, name)
    if isinstance(position, bool) or not str(position).strip().isdecimal() or int(position) < 1:
        raise BoardError(f"position '{position}' must be a whole number ≥ 1")
    new = _place(conn, name, row["role"], row["level"], int(position))
    log_change(conn, actor, "profile", name, "position", row["position"], new)
    return _profile(conn, name)


def remove_profile(conn, name: str, actor: str) -> None:
    _materialize(conn, actor)
    row = _profile_row(conn, name)
    conn.execute("DELETE FROM profiles WHERE id=?", (row["id"],))
    _number_profiles(conn, [r["name"] for r in _group(conn, row["role"], row["level"])])
    log_change(conn, actor, "profile", name, "profile", row["role"], None)
    _check_profiles(conn)


# --- read ------------------------------------------------------------------------------------------------------

def show(conn, now: str) -> dict:
    """The whole squad configuration, never a secret; each account's `usage` is quota.current at `now`."""
    history = [{"at": r["created_at"], "actor": r["actor"], "entity": r["entity"], "name": r["name"],
                "field": r["field"], "old": r["old_value"], "new": r["new_value"]}
               for r in conn.execute("SELECT * FROM settings_events ORDER BY id DESC LIMIT ?", (_HISTORY,))]
    accounts = [{**wiring.accounts_ports(conn).accounts.account_dict(r),
                 "usage": current(wiring.quota_ports(conn), r["name"], now)}
                for r in wiring.accounts_ports(conn).accounts.all_accounts()]
    return {"settings": _settings(conn), "accounts": accounts, "profiles": _profiles(conn), "history": history,
            "harnesses": describe(), "subscriptions": subscriptions()}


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
        running = wiring.runs_ports(conn).runs.running_counts()
        mode_key = lambda a: (running.get(a["name"], 0), usage.get(a["name"]) or 0.0)
    else:
        last = wiring.runs_ports(conn).runs.last_run_by_account()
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
        account = wiring.accounts_ports(conn).accounts.account(p["account"])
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
            account = wiring.accounts_ports(conn).accounts.account(p["account"])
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
