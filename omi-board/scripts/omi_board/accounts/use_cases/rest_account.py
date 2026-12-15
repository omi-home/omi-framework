from ..ports import Ports
from ...shared.domain.stamps import utc_stamp


def rest_account(p: Ports, name: str, until: str | None, error: str | None, actor: str) -> None:
    row = p.accounts.account(name)
    until = None if until is None else utc_stamp(until)
    p.accounts.update_account(row["id"], resting_until=until, last_error=error)
    p.accounts.log_change(actor, name, "resting_until", row["resting_until"], until)
    p.accounts.log_change(actor, name, "last_error", row["last_error"], error)
