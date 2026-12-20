from ..domain.account_rules import blank, check_account, check_prices, check_quota, secret_fields
from ..ports import Ports
from ...shared.domain.errors import BoardError

_EDITABLE = frozenset({"secret", "base_url", "protocol", "auth_header", "enabled", "prices", "rename",
                       "quota_source", "min_balance", "quota_url"})


def edit_account(p: Ports, name: str, actor: str, **fields) -> dict:
    unknown = set(fields) - _EDITABLE
    if unknown:
        raise BoardError(f"cannot edit account field {', '.join(sorted(unknown))}")
    row = p.accounts.account(name)
    changes = {}
    protocol = blank(fields["protocol"]) if "protocol" in fields else row["protocol"]
    base_url = blank(fields["base_url"]) if "base_url" in fields else row["base_url"]
    if "auth_header" in fields:
        auth_header = blank(fields["auth_header"])
    elif protocol != row["protocol"]:
        auth_header = None   # a new protocol takes its own default
    else:
        auth_header = row["auth_header"]
    auth_header = check_account(row["kind"], protocol, auth_header, base_url, None)
    for column, value in (("protocol", protocol), ("auth_header", auth_header), ("base_url", base_url)):
        if value != row[column]:
            changes[column] = value
            p.accounts.log_change(actor, name, column, row[column], value)
    quota = {"quota_source": blank(fields["quota_source"]) if "quota_source" in fields else row["quota_source"],
             "min_balance": fields["min_balance"] if "min_balance" in fields else row["min_balance"],
             "quota_url": blank(fields["quota_url"]) if "quota_url" in fields else row["quota_url"]}
    check_quota(row["kind"], quota["quota_source"], quota["min_balance"], quota["quota_url"])
    if quota["min_balance"] is not None:
        quota["min_balance"] = float(quota["min_balance"])
    for column, value in quota.items():
        if value != row[column]:
            changes[column] = value
            p.accounts.log_change(actor, name, column, row[column], value)
    if "enabled" in fields:
        enabled = 1 if fields["enabled"] else 0
        if enabled != row["enabled"]:
            changes["enabled"] = enabled
            p.accounts.log_change(actor, name, "enabled", bool(row["enabled"]), bool(enabled))
    for key, value in check_prices(fields.get("prices")).items():
        if value != row[f"price_{key}"]:
            changes[f"price_{key}"] = value
            p.accounts.log_change(actor, name, f"price_{key}", row[f"price_{key}"], value)
    if "secret" in fields:
        changes.update(secret_fields(fields["secret"], p.secret_box.seal))
        # A replaced secret logs "changed" -> "changed": the row is the history, the values never hold the secret.
        p.accounts.log_change(actor, name, "secret", "changed" if row["secret"] is not None else None,
                              None if changes["secret"] is None else "changed",
                              always=changes["secret"] is not None)
    new_name = name
    if fields.get("rename") is not None and fields["rename"].strip() != name:
        new_name = fields["rename"].strip()
        if not new_name:
            raise BoardError("account name cannot be empty")
        if p.accounts.exists(new_name):
            raise BoardError(f"account '{new_name}' already exists")
        changes["name"] = new_name
        p.accounts.log_change(actor, name, "name", name, new_name)
        # agent_runs.account holds the name, not the id: keep the run history with the account.
        p.runs.rename_account(new_name, name)
    p.accounts.update_account(row["id"], **changes)
    p.profiles.check_profiles()
    return p.accounts.account_dict(p.accounts.account(new_name))
