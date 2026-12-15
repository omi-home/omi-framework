from ..domain.samples import is_due
from ..ports import Ports
from ...shared.domain.providers import provider_of
from ...shared.domain.stamps import utc_stamp


def due(p: Ports, now: str, last_try: dict[str, str]) -> list[str]:
    """Enabled accounts with a provider read and a secret, not resting, whose newest sample (if any) and last try
    (if any) are at least `quota_refresh_minutes` old; [] when that setting is 0. `last_try`: account → stamp of the
    poller's last try."""
    minutes = p.accounts.settings()["quota_refresh_minutes"]
    if minutes == 0:
        return []
    now = utc_stamp(now)
    return [row["name"] for row in p.quota.enabled_accounts()
            if is_due(row, last_try.get(row["name"]), p.readers.reader_for(provider_of(row)) is not None, now,
                      minutes)]
