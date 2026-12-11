"""Calendar dates for API inputs, such as a gathering's start and end day."""

from datetime import UTC, date, datetime, time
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
