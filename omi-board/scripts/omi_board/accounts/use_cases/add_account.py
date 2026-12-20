from ..domain.account_rules import PRICES, blank, check_account, check_prices, check_quota, clean_models, \
    clean_secret, place, secret_fields
from ..ports import Ports
from ...shared.domain.errors import BoardError


def add_account(p: Ports, name: str, kind: str, actor: str, protocol=None, auth_header=None, base_url=None,
                secret=None, priority=None, prices=None, models=None, quota_source=None, min_balance=None,
                quota_url=None) -> dict:
    name = (name or "").strip()
    if not name:
        raise BoardError("account name cannot be empty")
    if p.accounts.exists(name):
        raise BoardError(f"account '{name}' already exists")
    protocol, auth_header, base_url = blank(protocol), blank(auth_header), blank(base_url)
    secret = clean_secret(secret)
    auth_header = check_account(kind, protocol, auth_header, base_url, priority if kind == "api" else None)
    prices = check_prices(prices)
    quota_source, quota_url = blank(quota_source), blank(quota_url)
    if kind == "subscription" and quota_source is None:
        quota_source = "claude-subscription"
    check_quota(kind, quota_source, min_balance, quota_url)
    min_balance = None if min_balance is None else float(min_balance)
    last = len(p.accounts.subscription_names()) if kind == "subscription" else None
    models = clean_models(models or ())
    # A subscription with no models is off until its models are set: an enabled profile needs its model on it.
    enabled = 0 if kind == "subscription" and not models else 1
    sealed = secret_fields(secret, p.secret_box.seal)
    account_id = p.accounts.insert_account(name, kind, protocol, auth_header, base_url, sealed["secret"],
                                           sealed["secret_hint"], None if last is None else last + 1,
                                           {k: prices.get(k) for k in PRICES}, enabled, quota_source, min_balance,
                                           quota_url)
    for model in models:
        p.accounts.add_model(account_id, model)
    p.accounts.log_change(actor, name, "account", None, kind)
    if secret is not None:
        p.accounts.log_change(actor, name, "secret", None, "changed")
    for field, value in (("quota_source", quota_source), ("min_balance", min_balance), ("quota_url", quota_url)):
        p.accounts.log_change(actor, name, field, None, value)   # None -> None logs nothing
    if kind == "subscription" and priority is not None:
        row = p.accounts.account(name)
        names, position = place(p.accounts.subscription_names(), name, priority)
        p.accounts.renumber(names)
        p.accounts.log_change(actor, name, "priority", row["priority"], position)
    p.profiles.check_profiles()
    return p.accounts.account_dict(p.accounts.account(name))
