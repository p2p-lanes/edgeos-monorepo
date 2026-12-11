"""Calendar dates for API inputs, such as a gathering's start and end day."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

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


def end_of_day_utc(day: date) -> datetime:
    """Midnight UTC at the end of ``day`` (the start of the next day)."""
    return start_of_day_utc(day + timedelta(days=1))


def today_utc(now: datetime | None = None) -> date:
    """The current calendar day in UTC. A naive ``now`` is read as UTC."""
    if now is None:
        return datetime.now(UTC).date()
    return now.astimezone(UTC).date() if now.tzinfo else now.date()


def has_gathering_ended(end_date: date | None, now: datetime | None = None) -> bool:
    """Whether a gathering whose last day is ``end_date`` is over.

    ``end_date`` is inclusive: the gathering runs through that whole day and
    counts as ended only from the next day on, i.e. ``end_date < today``.
    Gatherings have no timezone of their own, so "today" is the UTC day.
    A gathering without an end date never ends by date.
    """
    if end_date is None:
        return False
    return end_date < today_utc(now)
