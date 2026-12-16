from ..domain.account_rules import place
from ..ports import Ports
from ...shared.domain.errors import BoardError


def move_account(p: Ports, name: str, priority, actor: str) -> None:
    row = p.accounts.account(name)
    if row["kind"] != "subscription":
        raise BoardError(f"account '{name}' is an api account: only subscriptions have a priority")
    names, position = place(p.accounts.subscription_names(), name, priority)
    p.accounts.renumber(names)
    p.accounts.log_change(actor, name, "priority", row["priority"], position)
