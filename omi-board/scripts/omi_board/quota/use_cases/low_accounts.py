from ..domain.samples import balance_out, is_low
from ..ports import Ports
from ...shared.domain.stamps import utc_stamp


def low_accounts(p: Ports, now: str) -> set[str]:
    """Enabled accounts whose newest balance is at or under their minimum, or expired."""
    now = utc_stamp(now)
    return {b["name"] for b in p.quota.balances()
            if b["balance"] is not None and is_low(b["min_balance"], balance_out(b["balance"]), now)}
