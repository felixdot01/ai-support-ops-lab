"""First-human-response SLA per plan (Lab 9). Pure functions, no I/O.

The targets come from the help center (kb/articles/20-contacting-support.md, "Response time targets"):
Free 72 hours and Starter 48 hours, counted on the clock; Pro 24 and Business 4 business hours, counted only
inside support hours, Monday to Friday 08:00 to 18:00 Central European Time. German public holidays are not
modelled (a known limitation).

Central European Time is computed with the EU summer-time rule (last Sunday of March to last Sunday of
October, 01:00 UTC), so the image needs no time-zone database.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

UTC = timezone.utc


@dataclass(frozen=True)
class Target:
    hours: float
    business_hours: bool


TARGETS = {
    "free": Target(72, False),
    "starter": Target(48, False),
    "pro": Target(24, True),
    "business": Target(4, True),
}
OPEN_HOUR, CLOSE_HOUR = 8, 18
WARN_AT = 0.8  # alert when 80% of the target has passed without a human reply


def _last_sunday(year: int, month: int) -> date:
    d = date(year, month, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def cet_offset(moment: datetime) -> timedelta:
    """UTC offset of Central European Time at `moment` (aware): +1 h, or +2 h in summer time."""
    m = moment.astimezone(UTC)
    start = datetime.combine(_last_sunday(m.year, 3), datetime.min.time(), UTC) + timedelta(hours=1)
    end = datetime.combine(_last_sunday(m.year, 10), datetime.min.time(), UTC) + timedelta(hours=1)
    return timedelta(hours=2 if start <= m < end else 1)


def to_cet(moment: datetime) -> datetime:
    return (moment.astimezone(UTC) + cet_offset(moment)).replace(tzinfo=None)


def _support_window(day: date) -> tuple[datetime, datetime] | None:
    """Support hours of a local day, in UTC, or None on a weekend."""
    if day.weekday() >= 5:
        return None
    opens = datetime(day.year, day.month, day.day, OPEN_HOUR)
    closes = datetime(day.year, day.month, day.day, CLOSE_HOUR)
    # the summer-time switch happens on a Sunday at 01:00 UTC, so a weekday has a single offset
    offset = cet_offset(datetime(day.year, day.month, day.day, 12, tzinfo=UTC))
    return (opens - offset).replace(tzinfo=UTC), (closes - offset).replace(tzinfo=UTC)


def business_seconds(start: datetime, end: datetime) -> float:
    """Seconds of support hours between two aware datetimes."""
    if end <= start:
        return 0.0
    total = 0.0
    day = to_cet(start).date()
    last = to_cet(end).date()
    while day <= last:
        window = _support_window(day)
        if window:
            lo, hi = max(start, window[0]), min(end, window[1])
            if hi > lo:
                total += (hi - lo).total_seconds()
        day += timedelta(days=1)
    return total


def due(start: datetime, plan: str) -> datetime:
    """When the first human reply is due for a customer waiting since `start`."""
    target = TARGETS[plan]
    if not target.business_hours:
        return start + timedelta(hours=target.hours)
    left = target.hours * 3600
    day = to_cet(start).date()
    while True:
        window = _support_window(day)
        if window and window[1] > start:
            lo = max(start, window[0])
            available = (window[1] - lo).total_seconds()
            if available >= left:
                return lo + timedelta(seconds=left)
            left -= available
        day += timedelta(days=1)


def elapsed_fraction(start: datetime, now: datetime, plan: str) -> float:
    """Share of the target already used (1.0 = due now)."""
    target = TARGETS[plan]
    seconds = business_seconds(start, now) if target.business_hours else max(0.0, (now - start).total_seconds())
    return seconds / (target.hours * 3600)


def status(start: datetime, now: datetime, plan: str, warn_at: float = WARN_AT) -> str:
    """"ok", "warning" (at least `warn_at` of the target used) or "breach" (past the target)."""
    used = elapsed_fraction(start, now, plan)
    if used >= 1.0:
        return "breach"
    return "warning" if used >= warn_at else "ok"
