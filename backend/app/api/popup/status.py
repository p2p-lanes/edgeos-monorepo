"""Whether a popup (gathering) is ended, derived at read time.

A popup is *effectively ended* when an organizer set ``status = ended`` (for
example to close it early), or when it is ``active`` and its last day is over
in its own timezone. Draft and archived popups never end by date.

"Its last day is over" is ``app.utils.calendar_date.has_gathering_ended``:
``end_date`` is an inclusive calendar day read in the gathering's timezone
(its event settings, UTC when it has none or one this server cannot resolve),
and a popup without an end date never ends by date. Nothing has to run on a
schedule for a popup to end; ``app.jobs.popup_ended_transition`` only persists
the derived value.

A draft or archived popup is *unpublished* (``is_popup_unpublished``): it is not
offered to portal users, whatever events or tickets it already holds.

Two forms of the ended rule live here and are tested against each other:

- ``is_popup_ended`` / ``effective_popup_status`` for a loaded popup.
- ``popup_past_last_day_clause`` / ``popup_ended_clause`` /
  ``popup_open_clause`` for SQL filters.
"""

from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from sqlalchemy import String, and_, any_, case, literal, not_, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import object_session
from sqlalchemy.sql.elements import ColumnElement

from app.api.popup.schemas import PopupStatus
from app.utils.calendar_date import gathering_zone, has_gathering_ended, today_in

if TYPE_CHECKING:
    from app.api.popup.models import Popups

_LOOKUP: Any = object()


def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now


def _status_value(popup: Any) -> str:
    status = popup.status
    return status.value if isinstance(status, PopupStatus) else str(status)


def _lookup_timezone(popup: "Popups") -> str | None:
    """The popup's configured timezone, read through the popup's own session.

    The session is the caller's (tenant-scoped for API requests) and the
    query is pinned to the popup's tenant as well. A popup that is not
    attached to a session is read in UTC, like one without settings.
    """
    from app.api.event_settings.models import EventSettings

    session = object_session(popup)
    if session is None:
        return None
    return session.execute(
        select(EventSettings.timezone).where(
            EventSettings.popup_id == popup.id,  # type: ignore[arg-type]
            EventSettings.tenant_id == popup.tenant_id,  # type: ignore[arg-type]
        )
    ).scalar_one_or_none()


def is_popup_past_last_day(
    popup: "Popups",
    now: datetime | None = None,
    *,
    timezone: str | None = _LOOKUP,
) -> bool:
    """Whether the popup's last day is over in its own timezone.

    Ignores ``status``. ``timezone`` defaults to the popup's event settings;
    it is only read when the answer depends on it, i.e. when ``end_date`` is
    within a day of today in UTC (no timezone is a full day away from UTC).
    """
    end_date: date | None = popup.end_date
    if end_date is None:
        return False
    now = _utc_now(now)
    utc_today = today_in(None, now)
    if end_date < utc_today - timedelta(days=1):
        return True
    if end_date > utc_today:
        return False
    if timezone is _LOOKUP:
        timezone = _lookup_timezone(popup)
    return has_gathering_ended(end_date, now, timezone)


def is_popup_ended(
    popup: "Popups",
    now: datetime | None = None,
    *,
    timezone: str | None = _LOOKUP,
) -> bool:
    """Whether the popup is in ended (recap, read-only) mode."""
    status = _status_value(popup)
    if status == PopupStatus.ended.value:
        return True
    if status != PopupStatus.active.value:
        return False
    return is_popup_past_last_day(popup, now, timezone=timezone)


def is_popup_unpublished(popup: "Popups") -> bool:
    """Draft or archived: only organizers, and managers of its events, see it."""
    return _status_value(popup) in (
        PopupStatus.draft.value,
        PopupStatus.archived.value,
    )


def effective_popup_status(
    popup: "Popups",
    now: datetime | None = None,
    *,
    timezone: str | None = _LOOKUP,
) -> PopupStatus:
    """The stored status, with ``active`` read as ``ended`` after the last day."""
    if is_popup_ended(popup, now, timezone=timezone):
        return PopupStatus.ended
    return PopupStatus(_status_value(popup))


def is_popup_open(
    popup: "Popups",
    now: datetime | None = None,
    *,
    timezone: str | None = _LOOKUP,
) -> bool:
    """Active and not past its last day: what ``status == active`` used to mean."""
    return _status_value(popup) == PopupStatus.active.value and not (
        is_popup_past_last_day(popup, now, timezone=timezone)
    )


# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------


@cache
def _known_timezones() -> tuple[str, ...]:
    from zoneinfo import available_timezones

    return tuple(sorted(available_timezones()))


@cache
def _known_zones() -> tuple[tuple[str, ZoneInfo], ...]:
    """Every known timezone with its loaded zone, kept for the process.

    ``ZoneInfo`` only keeps a handful of zones strongly referenced, so asking
    for all ~600 of them on every query re-read each one from disk. Holding
    them here costs about 2 MB once.
    """
    return tuple((name, gathering_zone(name)) for name in _known_timezones())


def _timezones_by_local_day(now: datetime) -> dict[date, list[str]]:
    """Every timezone this server knows, grouped by its current calendar day.

    Computes ``today_in`` (the function ``has_gathering_ended`` uses) with
    each zone already loaded, so SQL and Python agree on what day it is in
    each timezone.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    groups: dict[date, list[str]] = {}
    for name, zone in _known_zones():
        groups.setdefault(now.astimezone(zone).date(), []).append(name)
    return groups


def _popup_timezone_column() -> Any:
    """The popup's configured timezone (NULL when it has no event settings)."""
    from app.api.event_settings.models import EventSettings
    from app.api.popup.models import Popups

    return (
        select(EventSettings.timezone)
        .where(
            EventSettings.popup_id == Popups.id,  # type: ignore[arg-type]
            EventSettings.tenant_id == Popups.tenant_id,  # type: ignore[arg-type]
        )
        .correlate(Popups)
        .scalar_subquery()
    )


def popup_past_last_day_clause(now: datetime | None = None) -> ColumnElement[bool]:
    """SQL twin of ``is_popup_past_last_day`` for ``Popups`` rows.

    The day it is in each timezone is computed here in Python and inlined as
    a ``CASE`` over the popup's timezone name, so Postgres never converts
    between zones: a name Postgres does not know cannot fail the query, and a
    name this server does not know falls back to UTC like
    ``gathering_timezone_name`` does.
    """
    from app.api.popup.models import Popups

    now = _utc_now(now)
    utc_today = today_in(None, now)
    timezone = _popup_timezone_column()
    # Each group of names is one array parameter (``= ANY(...)``) rather than
    # an ``IN`` list of ~300 parameters: the statement text stays the same
    # from call to call, so it is small to send and parse and is cached.
    whens = [
        (timezone == any_(literal(names, ARRAY(String))), literal(day))
        for day, names in sorted(_timezones_by_local_day(now).items())
        if day != utc_today
    ]
    local_today = case(*whens, else_=literal(utc_today)) if whens else utc_today
    return and_(
        Popups.end_date.is_not(None),  # type: ignore[union-attr]
        # Cheap bounds first; the CASE only decides the days next to today.
        Popups.end_date <= utc_today,  # type: ignore[operator]
        or_(
            Popups.end_date < utc_today - timedelta(days=1),  # type: ignore[operator]
            Popups.end_date < local_today,  # type: ignore[operator]
        ),
    )


def popup_ended_clause(now: datetime | None = None) -> ColumnElement[bool]:
    """SQL twin of ``is_popup_ended``."""
    from app.api.popup.models import Popups

    return or_(
        Popups.status == PopupStatus.ended,  # ty: ignore[invalid-argument-type]
        and_(
            Popups.status == PopupStatus.active,  # ty: ignore[invalid-argument-type]
            popup_past_last_day_clause(now),
        ),
    )


def popup_open_clause(now: datetime | None = None) -> ColumnElement[bool]:
    """SQL twin of ``is_popup_open``."""
    from app.api.popup.models import Popups

    return and_(
        Popups.status == PopupStatus.active,  # ty: ignore[invalid-argument-type]
        not_(popup_past_last_day_clause(now)),
    )
