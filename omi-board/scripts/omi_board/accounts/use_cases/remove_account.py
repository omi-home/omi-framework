from ..ports import Ports
from ...shared.domain.errors import BoardError


def remove_account(p: Ports, name: str, actor: str) -> None:
    row = p.accounts.account(name)
    pinned = p.accounts.pinned_by(row["id"])
    if pinned:
        raise BoardError(f"account '{name}' is pinned by profile {', '.join(pinned)}: unpin or remove it first")
    p.accounts.delete_account(row["id"])   # models and usage samples cascade
    p.accounts.log_change(actor, name, "account", row["kind"], None)
    if row["kind"] == "subscription":
        p.accounts.renumber(p.accounts.subscription_names())
    p.profiles.check_profiles()
