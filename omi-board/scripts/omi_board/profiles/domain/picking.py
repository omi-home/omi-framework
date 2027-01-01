"""Picking: whether an account rests or sits below quota_threshold, the answer's shape, and today's order."""
from ...shared.domain.stamps import utc_stamp

def resting(account, now: str) -> bool:
    # Both sides are utc_stamp strings (rest_account and pick normalise them), so text order is time order.
    return account["resting_until"] is not None and account["resting_until"] > now


def rest_of(account, now: str, full: dict[str, str] | None = None) -> tuple[str, str] | None:
    """(until, reason) when `account` cannot run now, else None; `full` maps subscriptions at the quota threshold
    to the latest reset of their over-threshold windows."""
    now = utc_stamp(now)
    own = account["resting_until"] if resting(account, now) else None
    threshold = (full or {}).get(account["name"])
    threshold = utc_stamp(threshold) if threshold is not None else None
    if threshold is not None and threshold <= now:
        threshold = None
    if threshold is not None and (own is None or threshold > own):
        return threshold, f"over the quota threshold, resting until {threshold}"
    until = own if own is not None else threshold
    return None if until is None else (until, f"resting until {until}")


def answer(p: dict, account) -> dict:
    return {"profile": p["name"], "role": p["role"], "harness": p["harness"], "model": p["model"],
            "effort": p["effort"], "account": account["name"], "kind": account["kind"],
            "protocol": account["protocol"], "auth_header": account["auth_header"], "base_url": account["base_url"],
            "fast_model": account["fast_model"], "level": p["level"]}


def below(threshold, usage, low=None):
    """Whether an account is below quota_threshold: unknown usage counts as below; an account in `low` never is."""
    usage, low = usage or {}, low or set()
    return lambda a: a["name"] not in low and (threshold >= 100 or usage.get(a["name"]) is None
                                               or usage[a["name"]] < threshold / 100)


def order(candidates: list, mode: str, threshold_usage, threshold: int, running: dict, last_run: dict,
          low: set[str] | None = None) -> list:
    """Candidates (profile, account) in today's order → pick order: below quota_threshold first (an account in `low` after every other), then (every mode
    except priority) subscriptions before API accounts, then the account_pick mode key (least_used: running runs,
    then usage; round_robin: oldest last run), then today's order."""
    # shortcut: two picks that start close together can still get the same account under least_used/round_robin
    # until the first one's run row is written (now right after the pick). Upgrade: a pick-time reservation.
    is_below, usage, low = below(threshold, threshold_usage, low), threshold_usage or {}, low or set()
    if mode == "priority":
        return sorted(candidates, key=lambda c: (c[1]["name"] in low, not is_below(c[1])))
    if mode == "least_used":
        mode_key = lambda a: (running.get(a["name"], 0), usage.get(a["name"]) or 0.0)
    else:
        mode_key = lambda a: (last_run.get(a["name"]) or "",)
    return sorted(candidates, key=lambda c: (c[1]["name"] in low, not is_below(c[1]), c[1]["kind"] != "subscription", *mode_key(c[1])))
