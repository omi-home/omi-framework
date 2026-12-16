from ..ports import Ports
from ...shared.domain.stamps import utc_stamp


def current(p: Ports, account: str, now: str) -> dict:
    """Per window the newest sample whose reset is still ahead (else None), when the account was last seen and the
    source of that newest sample, and what the squad's runs on this account used since each current window started
    (None when it is unknown)."""
    row = p.accounts.account(account)
    return p.quota.usage(row["id"], account, utc_stamp(now))
