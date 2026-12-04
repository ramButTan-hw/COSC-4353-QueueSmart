"""Time zones for reports: which zone a request uses, and the local calendar days its date filters cover.

Stored times stay UTC Unix milliseconds. Only what a person reads or picks is local: the times printed in a
report and the days chosen in its date filters. A day runs from one local midnight to the next, so days on
which daylight saving time starts or ends are 23 or 25 hours long.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import config
from app.activity.history import date_range
from app.errors import ApiError


def resolve(name: str | None) -> ZoneInfo:
    """The zone with this IANA name (such as America/Chicago), or the configured default when name is None."""
    name = config.REPORT_TIMEZONE if name is None else name
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ApiError(422, "validation_error", "Request is invalid.",
                       fields={"tz": "Must be an IANA time zone such as America/Chicago."}) from error


def _midnight(day: str, zone: ZoneInfo) -> int:
    local = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=zone)
    return int(local.timestamp() * 1000)


def day_range(from_date: str | None, to_date: str | None, zone: ZoneInfo) -> tuple[int | None, int | None]:
    """[start, end) in UTC milliseconds covering from_date through to_date (YYYY-MM-DD, inclusive) in zone.
    Bad or reversed dates raise the same 422 errors as the history endpoint."""
    date_range(from_date, to_date)  # validation only
    start = None if from_date is None else _midnight(from_date, zone)
    end = None
    if to_date is not None:
        next_day = (datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        end = _midnight(next_day, zone)
    return start, end
