"""The rules of an account: kinds, protocols and their auth header, prices, a secret fit for an HTTP header, model
names, the subscription order, and which harness can use it.
"""
import math
from collections.abc import Callable

from .secret_hint import hint
from ...shared.domain.errors import BoardError
from ...shared.domain.harnesses import HARNESSES
from ...shared.domain.providers import provider_of
from ...shared.domain.quota_sources import source_info

PROTOCOLS = ("anthropic-messages", "openai-chat", "openai-responses", "google")
AUTH_HEADERS = ("bearer", "x-api-key")
KINDS = ("subscription", "api")
PRICES = ("input", "output", "cache_read", "cache_write")


def check_account(kind, protocol, auth_header, base_url, priority) -> str | None:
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


def check_quota(kind, quota_source, min_balance, quota_url) -> None:
    """The quota fields of an account: a source that fits its kind, an https quota_url only where the source has an
    overridable URL, a min_balance ≥ 0 only with a balance source."""
    info = None if quota_source is None else source_info(quota_source)
    if info is not None and info["kind"] != kind:
        raise BoardError(f"quota source '{quota_source}' is for {info['kind']} accounts, not {kind}")
    if quota_url is not None:
        if not quota_url.startswith("https://"):
            raise BoardError("quota_url must start with https://")
        if info is None:
            raise BoardError("quota_url needs a quota source")
        if info["default_url"] is None:
            raise BoardError(f"quota source '{quota_source}' reads a fixed URL: no quota_url")
    if min_balance is not None:
        if not isinstance(min_balance, (int, float)) or isinstance(min_balance, bool) \
                or not math.isfinite(min_balance) or min_balance < 0:
            raise BoardError("min_balance must be a number ≥ 0")
        if info is None:
            raise BoardError("min_balance needs a balance quota source")
        if info["shape"] != "balance":
            raise BoardError(f"min_balance needs a balance quota source, not '{quota_source}' ({info['shape']})")


def blank(value):
    return value.strip() or None if isinstance(value, str) else value


def check_prices(prices) -> dict:
    prices = prices or {}
    unknown = set(prices) - set(PRICES)
    if unknown:
        raise BoardError(f"unknown price {', '.join(sorted(unknown))}: use {', '.join(PRICES)}")
    for key, value in prices.items():
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0):
            raise BoardError(f"price {key} must be a number ≥ 0")
    return prices


def clean_secret(secret):
    """A secret without a leading BOM or surrounding whitespace (a Windows pipe adds both); None when blank.
    It goes in an HTTP header, so a character outside latin-1 is refused here, at write time."""
    secret = blank(secret.lstrip("\ufeff") if isinstance(secret, str) else secret)
    if secret is not None:
        try:
            secret.encode("latin-1")
        except UnicodeEncodeError:
            raise BoardError("secret has a character that cannot go in an HTTP header") from None
    return secret


def secret_fields(secret, seal: Callable[[str], bytes]) -> dict:
    """The `secret` and `secret_hint` columns of `secret`, sealed by `seal`; both None when it is blank."""
    secret = clean_secret(secret)
    if secret is None:
        return {"secret": None, "secret_hint": None}
    return {"secret": seal(secret), "secret_hint": hint(secret)}


def clean_models(models) -> list[str]:
    out = []
    for model in models:
        model = (model or "").strip()
        if not model:
            raise BoardError("a model name cannot be empty")
        if model not in out:
            out.append(model)
    return out


def place(names, name, priority) -> tuple[list[str], int]:
    """The subscription order with `name` at `priority` (1-based, clamped to the end) and the position it got."""
    if isinstance(priority, bool) or not str(priority).strip().isdecimal() or int(priority) < 1:
        raise BoardError(f"priority '{priority}' must be a whole number ≥ 1")
    names = [n for n in names if n != name]
    position = min(int(priority), len(names) + 1)
    names.insert(position - 1, name)
    return names, position


def usable_by(account, harness: str) -> bool:
    return provider_of(account) in HARNESSES[harness].ACCOUNTS
