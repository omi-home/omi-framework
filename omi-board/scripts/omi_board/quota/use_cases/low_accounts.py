from ..domain.samples import balance_out, is_low
from ..ports import Ports
from ...shared.domain.errors import BoardError


def _judged(b: dict, now: str) -> bool:
    """Low, or expired; False when the balance cannot be judged (a stored expiry that is not a stamp)."""
    try:
        return is_low(b["min_balance"], b["balance"] and balance_out(b["balance"]), now)
    except BoardError:
        return False


def low_accounts(p: Ports, now: str) -> set[str]:
    """Enabled accounts whose newest balance is at or under their minimum, or expired."""
    return {b["name"] for b in p.quota.balances() if _judged(b, now)}
