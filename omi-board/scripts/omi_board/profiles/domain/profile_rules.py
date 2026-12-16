"""A profile's own fields: role, level, effort, harness, model, and the pin rule for a harness with no subscription.

The pin/model checks against the accounts live in the use cases (`check_profile`), which read the accounts through
their port; a profile used here is a dict with the stored profile keys.
"""
from ...items.domain.catalog import LEVELS
from ...shared.domain.errors import BoardError
from ...shared.domain.harnesses import HARNESSES
from .defaults import EFFORTS, ROLES


def profile_order(p) -> tuple:
    """Levels high, medium, low; engineers before reviewers; then position (1 = tried first)."""
    return -LEVELS.index(p["level"]), ROLES.index(p["role"]), p["position"]


def check_profile_shape(p: dict, subscriptions=()) -> None:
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
    if p["account"] is None and not any(a in subscriptions for a in HARNESSES[p["harness"]].ACCOUNTS):
        raise BoardError(f"profile {name}: harness {p['harness']} runs no subscription: it must pin an account")
