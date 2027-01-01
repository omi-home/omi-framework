"""pick / pick_for: the account (and profile) a run uses now."""
from ..domain.defaults import ROLES
from ..domain.off_hours import off_until, until_label
from ..domain.picking import answer, order, rest_of
from ..ports import Ports
from ...items.domain.catalog import LEVELS
from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import parse_stamp, utc_stamp


def _ready_subscriptions(p: Ports, now: str, full: dict[str, str] | None = None) -> list:
    return [a for a in p.accounts.subscription_accounts()
            if a["secret"] is not None and rest_of(a, now, full) is None]


def _earliest_rest(candidates: list, now: str, full: dict[str, str] | None = None) -> tuple[str, str]:
    """The (until, reason) of the subscription that is free first."""
    return min((r for a in candidates if (r := rest_of(a, now, full)) is not None), key=lambda r: r[0])


def _ordered(p: Ports, candidates: list, threshold_usage, low=None) -> list:
    values = p.settings.settings_values()
    mode, threshold = values["account_pick"], values["quota_threshold"]
    running = p.runs.running_counts() if mode == "least_used" else {}
    last = p.runs.last_run_by_account() if mode != "priority" else {}
    return order(candidates, mode, threshold_usage, threshold, running, last, low)


def pick(p: Ports, profile: str, now: str, threshold_usage: dict[str, float] | None = None,
         low: set[str] | None = None, full: dict[str, str] | None = None) -> dict:
    """The account a run of `profile` uses now. Pinned → that account. Unpinned → the first ready enabled
    subscription with a secret, ordered by account_pick, skipping those at or above quota_threshold while
    one is below (unknown usage counts as below), resting or over `full`; accounts in `low` come last.
    Nothing ready → BoardError("quota: ..."). Off hours are ignored: a fix round and `run --profile` go on
    inside them."""
    found = next((x for x in p.profiles.all_profiles() if x["name"] == profile), None)
    if found is None:
        raise BoardError(f"unknown profile '{profile}'")
    if not found["enabled"]:
        raise BoardError(f"profile {profile} is off")
    now = utc_stamp(now)
    if found["account"] is not None:
        account = p.accounts.account(found["account"])
        if not account["enabled"]:
            raise BoardError(f"quota: account '{account['name']}' pinned by profile {profile} is turned off")
        if account["secret"] is None:
            raise BoardError(f"account '{account['name']}' pinned by profile {profile} has no secret")
        if rest := rest_of(account, now, full):
            raise BoardError(f"quota: {account['name']} {rest[1]}")
    else:
        candidates = [a for a in p.accounts.subscription_accounts() if a["secret"] is not None]
        if not candidates:
            raise BoardError("quota: no enabled subscription with a secret")
        ready = [a for a in candidates if rest_of(a, now, full) is None]
        if not ready:
            raise BoardError(f"quota: every subscription {_earliest_rest(candidates, now, full)[1]}")
        account = _ordered(p, [(found, a) for a in ready], threshold_usage, low)[0][1]
    return answer(found, account)


def pick_for(p: Ports, role: str, level: str, now: str, threshold_usage: dict[str, float] | None = None,
             low: set[str] | None = None, exclude: frozenset[str] = frozenset(),
             full: dict[str, str] | None = None) -> dict:
    """The profile and account a `role` run of a `level` task uses now: the profiles of role + level by position,
    the first that can run on an account below quota_threshold; when none is below, the first that can run at all;
    accounts ordered by account_pick, those in `low` after every other runnable one. Profiles in `exclude` are
    passed by (skipped in this step), as are profiles inside their off hours (`off hours until <time>`), after the
    skipped, off and account reasons. `pick` ignores off hours.
    None → BoardError("quota: no <role> profile of level <level> can run; <name>: <why>; ...")."""
    if role not in ROLES:
        raise BoardError(f"role '{role}' must be one of {', '.join(ROLES)}")
    if level not in LEVELS:
        raise BoardError(f"level '{level}' must be low, medium or high")
    now = utc_stamp(now)
    local = parse_stamp(now).astimezone()
    subscriptions = _ready_subscriptions(p, now, full)
    with_secret = [] if subscriptions else [a for a in p.accounts.subscription_accounts() if a["secret"] is not None]
    # every subscription rests or is full: say until when, so the task waits for one instead of stopping as infra
    no_subscription = (_earliest_rest(with_secret, now, full)[1] if with_secret else "no subscription ready")
    runnable, why = [], []   # (profile, accounts it can run on, in order)
    for profile in (x for x in p.profiles.all_profiles() if (x["role"], x["level"]) == (role, level)):
        if profile["name"] in exclude:
            accounts, reason = [], "skipped in this step"
        elif not profile["enabled"]:
            accounts, reason = [], "off"
        elif profile["account"] is None:
            accounts, reason = subscriptions, no_subscription
        else:
            account = p.accounts.account(profile["account"])
            reason = ("account off" if not account["enabled"] else "no secret" if account["secret"] is None
                      else (rest_of(account, now, full) or (None, None))[1])
            accounts = [] if reason else [account]
        if accounts and (end := off_until(profile.get("off_hours"), local)) is not None:
            accounts, reason = [], f"off hours until {until_label(end, local)}"
        if accounts:
            runnable.append((profile, accounts))
        else:
            why.append(f"; {profile['name']}: {reason}")
    if candidates := _ordered(p, [(profile, a) for profile, accounts in runnable for a in accounts], threshold_usage, low):
        return answer(*candidates[0])
    raise BoardError(f"quota: no {role} profile of level {level} can run" + "".join(why))
