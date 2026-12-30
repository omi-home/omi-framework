"""A usage-limit text's reset stamp (pure; resting an account is a use case)."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # datetime.weekday() order
REST_WITHOUT_RESET = timedelta(hours=1)   # a usage-limit text without a reset time


def _iso_moment(resets: str | None) -> datetime | None:
    """The moment of an ISO time with a zone; None for any other text."""
    try:
        moment = datetime.fromisoformat(resets or "")
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def reset_stamp(resets: str | None, now: datetime) -> str:
    """The UTC stamp of a usage-limit text's reset ("3:45pm", "17:30", "5pm (Europe/Berlin)"): the next such time
    in the named zone or else local time; with a weekday ("Mon 12:00am") the next such time on that weekday. A date
    part is ignored (the reset is a lower bound). An ISO time with a zone is that very moment. None, unreadable or an
    ISO time that is not ahead: one hour from `now`."""
    if iso := _iso_moment(resets):
        moment = iso if iso > now else now + REST_WITHOUT_RESET
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    zone = now.tzinfo
    m = re.search(r"\(([^)]+)\)", resets or "")
    if m:
        try:
            zone = timezone.utc if m.group(1).upper() == "UTC" else ZoneInfo(m.group(1))
        except (ValueError, ZoneInfoNotFoundError):
            pass
    t = (re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]m)\b", resets or "", re.I)
         or re.search(r"\b(\d{1,2}):(\d{2})()\b", resets or ""))
    if t is None or int(t.group(1)) > 23 or int(t.group(2) or 0) > 59:
        moment = now + REST_WITHOUT_RESET
    else:
        hour = int(t.group(1)) % 12 + (12 if t.group(3).lower() == "pm" else 0) if t.group(3) else int(t.group(1))
        local = now.astimezone(zone)
        moment = local.replace(hour=hour, minute=int(t.group(2) or 0), second=0, microsecond=0)
        day = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", resets.split("(")[0], re.I)   # not the zone
        if day:
            moment += timedelta(days=(WEEKDAYS.index(day.group(1).lower()) - local.weekday()) % 7)
        if moment <= local:
            moment += timedelta(days=7 if day else 1)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
