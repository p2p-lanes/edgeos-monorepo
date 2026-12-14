"""Calendar dates for API inputs, such as a gathering's start and end day."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BeforeValidator


def _calendar_day(value: Any) -> Any:
    """Keep the day a client wrote, even when it sent a full timestamp.

    ``"2027-05-14T03:00:00Z"`` becomes 2027-05-14: the day is taken as written,
    never converted between timezones.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str) and len(value) > 10 and value[10] in "T ":
        return value[:10]
    return value


CalendarDate = Annotated[date, BeforeValidator(_calendar_day)]


def start_of_day_utc(day: date) -> datetime:
    """Midnight UTC at the start of ``day``."""
    return datetime.combine(day, time.min, UTC)


def gathering_timezone_name(name: str | None) -> str:
    """The IANA timezone a gathering's calendar days are read in.

    A gathering's timezone lives in its event settings. When it has none, or
    one this server cannot resolve, its days are read in UTC. This is the one
    place that fallback is decided.
    """
    if name:
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            return "UTC"
        return name
    return "UTC"


def gathering_zone(name: str | None) -> ZoneInfo:
    """``gathering_timezone_name`` as a ``ZoneInfo``."""
    return ZoneInfo(gathering_timezone_name(name))


def start_of_day(day: date, timezone: str | None) -> datetime:
    """Midnight at the start of ``day`` in the gathering's timezone."""
    return datetime.combine(day, time.min, gathering_zone(timezone))


def end_of_day(day: date, timezone: str | None) -> datetime:
    """Midnight at the end of ``day`` (start of the next day) in ``timezone``."""
    return start_of_day(day + timedelta(days=1), timezone)


def today_in(timezone: str | None, now: datetime | None = None) -> date:
    """The current calendar day in the gathering's timezone.

    A naive ``now`` is read as UTC.
    """
    if now is None:
        now = datetime.now(UTC)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(gathering_zone(timezone)).date()


def has_gathering_ended(
    end_date: date | None,
    now: datetime | None = None,
    timezone: str | None = None,
) -> bool:
    """Whether a gathering whose last day is ``end_date`` is over.

    ``end_date`` is inclusive: the gathering runs through that whole day in its
    own timezone and counts as ended only from the next local day on, i.e.
    ``end_date < today`` in that timezone (UTC when it has none). A gathering
    without an end date never ends by date.
    """
    if end_date is None:
        return False
    return end_date < today_in(timezone, now)


def has_gathering_started(
    start_date: date | None,
    now: datetime | None = None,
    timezone: str | None = None,
) -> bool:
    """Whether a gathering whose first day is ``start_date`` has started:
    from the start of that day in its own timezone on."""
    if start_date is None:
        return False
    return start_date <= today_in(timezone, now)
