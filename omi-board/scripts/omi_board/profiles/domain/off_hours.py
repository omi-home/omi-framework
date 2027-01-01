"""Off hours of a profile: its one written form, the end of an off time, and its label (pure, local time)."""
from datetime import datetime, timedelta
import re

from ...shared.domain.errors import BoardError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEK = 7 * 1440
EXAMPLE = 'write them like "mon-fri 08:00-11:00,13:00-17:00"'
_TIME = re.compile(r"(\d{1,2}):(\d{2})")


class _Bad(Exception):
    pass


def _fail(value, why):
    raise BoardError(f"off hours '{value}': {why}; {EXAMPLE}")


def _days(token):
    if token == "daily":
        return list(range(7))
    if "-" in token:
        parts = token.split("-")
        if len(parts) != 2:
            raise _Bad(f"unknown day '{token}'")
        first, last = parts
        if first not in DAYS:
            raise _Bad(f"unknown day '{first}'")
        if last not in DAYS:
            raise _Bad(f"unknown day '{last}'")
        start, end = DAYS.index(first), DAYS.index(last)
        return list(range(start, end + 1)) if start <= end else list(range(start, 7)) + list(range(end + 1))
    if token not in DAYS:
        raise _Bad(f"unknown day '{token}'")
    return [DAYS.index(token)]


def _time(token):
    match = _TIME.fullmatch(token)
    if match is None:
        raise _Bad(f"'{token}' is not a time")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 24 or minute > 59 or (hour == 24 and minute):
        raise _Bad(f"'{token}' is not a time")
    return hour * 60 + minute, f"{hour:02d}:{minute:02d}"


def _span(token):
    parts = token.split("-")
    if len(parts) != 2:
        raise _Bad(f"'{token}' is not a time")
    start, start_text = _time(parts[0].strip())
    end, end_text = _time(parts[1].strip())
    if end <= start:
        raise _Bad(f"{start_text}-{end_text} must end after it starts")
    return (start, end), f"{start_text}-{end_text}"


def _intervals(rules):
    return [(day * 1440 + start, day * 1440 + end)
            for days, spans, _ in rules for day in days for start, end in spans]


def _covers_week(intervals):
    reach = 0
    for start, end in sorted(intervals):
        if start > reach:
            return False
        reach = max(reach, end)
    return reach >= WEEK


def _parse(text):
    rules = []
    for raw_rule in text.split(";"):
        rule = raw_rule.strip()
        parts = rule.lower().split(None, 1)
        if len(parts) != 2 or any("-" not in part for part in parts[1].split(",")):
            raise _Bad(f"'{rule}' is not days and hours")
        days = _days(parts[0])
        spans, written = [], []
        for raw_span in parts[1].split(","):
            span, span_text = _span(raw_span.strip())
            spans.append(span)
            written.append(span_text)
        rules.append((days, spans, f"{parts[0]} {','.join(written)}"))
    if _covers_week(_intervals(rules)):
        raise _Bad("they cover the whole week, turn the profile off instead")
    return rules, "; ".join(written for _, _, written in rules)


def normal_off_hours(value: str | None) -> str | None:
    """The checked off hours in their one written form, or None for no off hours."""
    if value is None or value.strip().lower() in ("", "none"):
        return None
    try:
        _, written = _parse(value)
    except _Bad as exc:
        _fail(value, str(exc))
    return written


def _holding(intervals, minute):
    week_minute = minute % WEEK
    for start, end in intervals:
        if start <= week_minute < end:
            return minute - week_minute + end
    return None


def off_until(off_hours: str | None, moment: datetime) -> datetime | None:
    """When the off hours holding `moment` end, or None when `moment` is outside them."""
    checked = normal_off_hours(off_hours)
    if checked is None:
        return None
    rules, _ = _parse(checked)
    intervals = _intervals(rules)
    minute = moment.weekday() * 1440 + moment.hour * 60 + moment.minute
    end = _holding(intervals, minute)
    if end is None:
        return None
    while True:
        nxt = _holding(intervals, end)
        if nxt is None:
            break
        end = nxt
    # shortcut: the offset of moment is kept, so a clock change inside the off hours shows the end one hour off until it happens; upgrade when that matters
    return moment.replace(second=0, microsecond=0) + timedelta(minutes=end - minute)


def until_label(until: datetime, moment: datetime) -> str:
    """`HH:MM` when both are on one date, else `Tue 06:00`."""
    if until.date() == moment.date():
        return until.strftime("%H:%M")
    return f"{DAY_LABELS[until.weekday()]} {until:%H:%M}"
