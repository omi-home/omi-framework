"""Board time stamps: `YYYY-MM-DDTHH:MM:SS.mmmZ` (NOW_SQL's format), so stored times compare correctly as text."""
from datetime import datetime, timezone

from .errors import BoardError


def utc_stamp(value: str) -> str:
    """An ISO-8601 time with a timezone ("Z" or an offset) in the board stamp format (NOW_SQL,
    `YYYY-MM-DDTHH:MM:SS.mmmZ`), so stored rest times and `now` compare correctly as text."""
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError as exc:
        raise BoardError(f"time '{value}' is not ISO-8601 (e.g. 2026-12-07T12:00:00Z)") from exc
    if parsed.tzinfo is None:
        raise BoardError(f"time '{value}' needs a timezone (Z or +hh:mm)")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{parsed.microsecond // 1000:03d}Z"


def stamp(moment: datetime) -> str:
    return utc_stamp(moment.isoformat())


def parse_stamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def epoch(value) -> str | None:
    """A Unix time in seconds as a stamp; None for anything that is not a usable number."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return stamp(datetime.fromtimestamp(value, timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None
