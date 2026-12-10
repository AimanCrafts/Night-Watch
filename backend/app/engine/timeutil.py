"""Time helpers. Bangladesh has no DST, so Asia/Dhaka is a fixed UTC+06:00 offset."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6), "Asia/Dhaka")

_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_ts(value: object) -> datetime | None:
    """Parse `YYYY-MM-DDTHH:MM:SS+06:00` (any explicit offset accepted) into Dhaka time."""
    if not isinstance(value, str) or not _TS_RE.fullmatch(value):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(DHAKA)


def parse_date(value: object) -> date | None:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def hour_bucket(dt: datetime) -> str:
    """The Dhaka clock hour an event happened in, e.g. 2026-12-10T23:00:00+06:00."""
    return dt.astimezone(DHAKA).replace(minute=0, second=0, microsecond=0).isoformat()


def whole_minutes(earlier: datetime, later: datetime) -> int:
    """Whole minutes from `earlier` to `later`, rounded down."""
    return int((later - earlier).total_seconds()) // 60
