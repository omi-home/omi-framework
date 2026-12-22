from typing import NoReturn

from ..domain.samples import limit, resting
from ..ports import Ports
from ...shared.domain.errors import BoardError
from ...shared.domain.quota_sources import read_url
from ...shared.domain.stamps import utc_stamp


def _fail(p: Ports, row: dict, account: str, actor: str, now: str, exc: Exception) -> NoReturn:
    """Record a failed read or store as the account's last_error (unless it rests: its error is why) and raise it
    as a BoardError; an exception that is not one is reported by type only, never by its text."""
    if not isinstance(exc, BoardError):
        exc = BoardError(f"{row['quota_source']}: unexpected answer ({type(exc).__name__})")
    if not resting(row, now):   # a resting account keeps why it rests
        with p.quota.transaction():
            p.quota.set_last_error(account, str(exc), actor)
    raise exc from None


def refresh(p: Ports, account: str, actor: str, now: str) -> dict:
    """Read an account's quota from its quota source now (Claude: the usage endpoint unless its Retry-After is still
    ahead, else one `max_tokens: 0` /v1/messages call read from its rate-limit headers). A failed read is raised and
    stored as the account's `last_error` (a `board_errors` exception, a locked board, passes through unchanged and
    stores nothing) unless the account rests (its error is why); a good one clears a read's
    error (not a rest's). Must run outside any transaction: it waits on the network and commits its own writes."""
    now = utc_stamp(now)
    row = p.accounts.account(account)
    reader = p.readers.reader_for(row["quota_source"])
    if reader is None:
        raise BoardError(f"account '{account}' has no quota read")
    try:
        source, samples = reader.read_quota(account, p.accounts.secret_of(account), now,
                                            url=read_url(row["quota_source"], row["base_url"], row["quota_url"]))
    except p.quota.board_errors:   # a locked board ends the tick: it is not the account's error
        raise
    except Exception as exc:
        _fail(p, row, account, actor, now, exc)
    try:
        with p.quota.transaction():
            row = p.accounts.account(account)
            if row["last_error"] is not None and not resting(row, now):
                p.quota.set_last_error(account, None, actor)
            p.quota.store_samples(row["id"], samples, now, source)
            answer, rest = limit(samples, row["resting_until"], now)
            if rest is not None:
                p.accounts.rest_account(account, rest["until"], rest["error"], actor)
    except (BoardError, *p.quota.board_errors):
        raise
    except Exception as exc:
        _fail(p, row, account, actor, now, exc)
    return {"account": account, "source": source, **answer, "usage": p.quota.usage(row["id"], account, now)}
