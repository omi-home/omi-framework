from ..domain.harness_events import PARSERS
from ..domain.samples import limit
from ..ports import Ports
from ...shared.domain.errors import BoardError
from ...shared.domain.stamps import utc_stamp


def record(p: Ports, account: str, line: str, actor: str, now: str, harness: str = "claudecode") -> dict:
    """Record every quota event of `harness` in `line` (one or more stream-json lines; others are skipped). Runs in
    the caller's transaction."""
    if harness not in PARSERS:
        raise BoardError(f"unknown harness '{harness}'")
    samples = [s for one in str(line).splitlines() for s in PARSERS[harness](one)]
    now = utc_stamp(now)
    row = p.accounts.account(account)
    p.quota.store_samples(row["id"], samples, now, "run")
    answer, rest = limit(samples, row["resting_until"], now)
    if rest is not None:
        p.accounts.rest_account(account, rest["until"], rest["error"], actor)
    return answer
