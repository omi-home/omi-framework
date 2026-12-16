"""A profile's own fields and its pin/model against the accounts (pure: rows, models and subscriptions are data).

The use cases read the accounts through their port and pass the rows here; a profile used here is a dict with the
stored profile keys.
"""
from ...accounts.domain.account_rules import usable_by
from ...items.domain.catalog import LEVELS
from ...shared.domain.errors import BoardError
from ...shared.domain.harnesses import HARNESSES
from .defaults import EFFORTS, REQUIRED_ROLES, ROLES


def profile_order(p) -> tuple:
    """Levels high, medium, low; engineers before reviewers; then position (1 = tried first)."""
    return -LEVELS.index(p["level"]), ROLES.index(p["role"]), p["position"]


def check_profile_shape(p: dict, subscription_providers=()) -> None:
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
    if p["account"] is None and not any(a in subscription_providers for a in HARNESSES[p["harness"]].ACCOUNTS):
        raise BoardError(f"profile {name}: harness {p['harness']} runs no subscription: it must pin an account")


def check_profile_pins(profile: dict, account, models: list[str]) -> None:
    """The pin rule for a pinned profile: the harness must be able to use the account, and its model must be on it."""
    name = profile["name"]
    if not usable_by(account, profile["harness"]):
        what = "a subscription" if account["kind"] == "subscription" else f"protocol {account['protocol']}"
        raise BoardError(f"profile {name}: harness {profile['harness']} cannot use account '{account['name']}'"
                         f" ({what})")
    if profile["model"] not in models:
        raise BoardError(f"profile {name}: model '{profile['model']}' is not in account '{account['name']}' models")


def check_unpinned_model(profile: dict, subscriptions) -> None:
    """An unpinned profile's model must be on every enabled subscription (`subscriptions`: (row, models) pairs)."""
    name = profile["name"]
    for account, models in subscriptions:
        if profile["model"] not in models:
            raise BoardError(f"profile {name}: model '{profile['model']}' is not in subscription '{account['name']}'"
                             " models (an unpinned profile's model must be on every enabled subscription)")


def check_required_roles(profiles: list[dict]) -> None:
    """omi-squad needs at least one profile of each required role."""
    for role in REQUIRED_ROLES:
        if not any(profile["role"] == role for profile in profiles):
            raise BoardError(f"omi-squad needs at least one {role} profile")


def _check_enabled_pin(profile: dict, pins, subscriptions) -> None:
    """One enabled profile's pin/model against the accounts; an unknown pinned name is an unknown account."""
    if profile["account"] is not None:
        if profile["account"] not in pins:
            raise BoardError(f"unknown account '{profile['account']}'")
        account, models = pins[profile["account"]]
        check_profile_pins(profile, account, models)
    else:
        check_unpinned_model(profile, subscriptions)


def check_profile(profile: dict, providers, pins, subscriptions) -> None:
    """One profile checked as if enabled: its shape, then its pin/model against the accounts."""
    check_profile_shape(profile, providers)
    _check_enabled_pin(profile, pins, subscriptions)


def check_profiles(profiles: list[dict], providers, pins, subscriptions) -> None:
    """Every profile's shape, an enabled one's pin/model (through check_profile), plus the required roles."""
    for profile in profiles:
        check_profile_shape(profile, providers)
    for profile in profiles:
        if profile["enabled"]:   # an off profile's model and pin are checked when it is turned on
            check_profile(profile, providers, pins, subscriptions)
    check_required_roles(profiles)
