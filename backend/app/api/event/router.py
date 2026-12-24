import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from loguru import logger
from pydantic import BaseModel
from sqlmodel import Session

from app.api.audit_log.actor import actor_from_human, actor_from_user
from app.api.audit_log.snapshot import compute_changes
from app.api.event import crud
from app.api.event.recurrence import (
    DEFAULT_MAX_OCCURRENCES,
    expand,
    format_rrule,
    parse_rrule,
)
from app.api.event.schemas import (
    AttendanceMode,
    DayEventCount,
    EventAdminNotes,
    EventAdminUpdate,
    EventAttendanceModeUpdate,
    EventAvailabilityCheck,
    EventAvailabilityResult,
    EventCalendarMeta,
    EventCalendarTrack,
    EventCheckInLink,
    EventCollaboratorPublic,
    EventCreate,
    EventHostOption,
    EventInvitationBulkCreate,
    EventInvitationBulkResult,
    EventInvitationPublic,
    EventPublic,
    EventPublicCalendarItem,
    EventPublicCalendarResponse,
    EventRecurringAvailabilityCheck,
    EventRecurringAvailabilityResult,
    EventShareMeta,
    EventStatus,
    EventUpdate,
    EventVisibility,
    OccurrenceConflict,
    OccurrenceRef,
    RecurrenceUpdate,
    TrackEventCount,
    VenueEventCount,
)
from app.api.event.series import build_series_summary
from app.api.event.series_schemas import EventSeriesSummary
from app.api.event_audit.crud import build_event_snapshot, record_event_audit
from app.api.event_audit.schemas import EventAuditAction
from app.api.event_venue.schemas import VenueBookingMode
from app.api.popup.guards import (
    CallerToken,
    ensure_api_key_popup,
    ensure_popup_events_writable,
    get_published_popup_or_404,
    resolve_api_key_popup_filter,
)
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.core.concurrency import run_async
from app.core.dependencies.tenants import PublicTenant
from app.core.dependencies.users import (
    AdminOrApiKey_EventsRead,
    AdminOrApiKey_EventsWrite,
    AdminOrApiKeySession_EventsRead,
    AdminOrApiKeySession_EventsWrite,
    CurrentHuman,
    CurrentOperator,
    CurrentPortalStaff,
    CurrentUser,
    HumanTenantSession,
    SessionDep,
    TenantSession,
    needs,
)
from app.core.rate_limit import RateLimit
from app.services.event_datetime import format_event_when
from app.services.event_itip import (
    bump_and_dispatch_cancel as _bump_and_dispatch_itip_cancel,
)
from app.services.event_itip import (
    bump_and_dispatch_update as _bump_and_dispatch_itip_update,
)
from app.services.event_itip import (
    calendar_fields_changed as _event_calendar_fields_changed,
)
from app.services.event_itip import (
    gather_event_recipients as _gather_event_recipients,
)
from app.services.event_itip import is_event_over
from app.services.event_itip import send_event_itip as _send_event_itip
from app.utils.calendar_date import end_of_day, start_of_day
from app.utils.email import email_in

router = APIRouter(prefix="/events", tags=["events"])


def _validate_group_event_rules(
    db,
    *,
    group_id: uuid.UUID | None,
    event_invitations_provided: bool,
    creator_human_id: uuid.UUID | None,
    popup_id: uuid.UUID,
) -> None:
    """Enforce server-side validators for group-scoped PRIVATE events.

    Called from create_event (admin) and create_portal_event (portal human)
    after schema-level validation has already rejected non-PRIVATE+group_id
    combinations.

    Validators (per design Decision 1a-1):
    1. Mutual exclusion: group_id + explicit EventInvitations → 422.
    2. enable_private_events gate: group.enable_private_events must be True → 422.
    3. Creator must be member: owner must have a GroupMembers row → 403.
       (Admin bypass: creator_human_id=None skips membership check.)
    """
    if group_id is None:
        return

    # Validator 1: mutual exclusion
    if event_invitations_provided:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Specify either group_id or invitations, not both. "
                "A group-scoped PRIVATE event uses group membership as the "
                "access control list; explicit invitations are not allowed."
            ),
        )

    # Validator 2a: popup-level feature flag. Gates the CREATE path only —
    # existing group-scoped events keep their read-side opacity regardless.
    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db, popup_id)
    if popup is not None and not popup.group_private_events_enabled:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Group-private events are not enabled for this event. "
                "An admin must enable them in the event settings first."
            ),
        )

    # Validator 2b: enable_private_events gate
    from app.api.group.crud import groups_crud

    group = groups_crud.get(db, group_id)
    if group is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Group not found.",
        )
    if not group.enable_private_events:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The selected group does not have private events enabled. "
                "An admin must enable enable_private_events on the group first."
            ),
        )

    # Validator 3: creator must be a current member (portal only; admin bypasses)
    if creator_human_id is not None:
        from app.api.group.crud import groups_crud as _gc

        member_group_ids = _gc.get_human_group_ids(db, creator_human_id, popup_id)
        if group_id not in member_group_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not a member of the specified group.",
            )


async def _send_event_invitation_emails(
    db,
    event,
    invited: list[EventInvitationPublic],
) -> None:
    """Dispatch iTIP REQUEST to the given freshly-created invitees."""
    recipients = [
        {
            "human_id": inv.human_id,
            "email": inv.email,
            "first_name": inv.first_name or "",
        }
        for inv in invited
        if inv.email
    ]
    await _send_event_itip(db, event, recipients, method="REQUEST")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _find_venue_open_hours_issue(
    db,
    venue,
    start_time: datetime,
    end_time: datetime,
) -> tuple[int, str] | None:
    """Return ``(400, message)`` if [start_time, end_time] falls outside
    the venue's open hours in the popup's timezone, else ``None``.

    Mirrors ``_compute_availability``'s "no weekly_hours = always open"
    convention so venues without a configured schedule keep working as
    they did before. The non-raising variant of
    :func:`_check_venue_open_hours`; recurring callers need to attach the
    occurrence label before raising.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from sqlmodel import select

    from app.api.event_venue.models import VenueExceptions, VenueWeeklyHours
    from app.api.event_venue.router import _resolve_popup_timezone

    weekly_rows = list(
        db.exec(
            select(VenueWeeklyHours).where(VenueWeeklyHours.venue_id == venue.id)
        ).all()
    )
    open_exceptions = list(
        db.exec(
            select(VenueExceptions)
            .where(VenueExceptions.venue_id == venue.id)
            .where(VenueExceptions.is_closed == False)  # noqa: E712
            .where(VenueExceptions.start_datetime < end_time)
            .where(VenueExceptions.end_datetime > start_time)
        ).all()
    )
    closed_exception = db.exec(
        select(VenueExceptions)
        .where(VenueExceptions.venue_id == venue.id)
        .where(VenueExceptions.is_closed == True)  # noqa: E712
        .where(VenueExceptions.start_datetime < end_time)
        .where(VenueExceptions.end_datetime > start_time)
    ).first()
    if closed_exception is not None:
        return (400, "Selected time falls outside the venue's open hours.")
    if not weekly_rows and not open_exceptions:
        return None  # no schedule configured = always open

    tz_name = _resolve_popup_timezone(db, venue.popup_id)
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")

    def _aware(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt

    s = _aware(start_time)
    e = _aware(end_time)

    expanded = _expand_weekly_slots(weekly_rows, tz, s, e)
    candidate_ranges: list[tuple[datetime, datetime]] = [
        (r_s, r_e) for r_s, r_e, _row in expanded
    ]
    for exc in open_exceptions:
        candidate_ranges.append((_aware(exc.start_datetime), _aware(exc.end_datetime)))

    if any(r_s <= s and e <= r_e for r_s, r_e in candidate_ranges):
        return None

    return (400, "Selected time falls outside the venue's open hours.")


def _check_venue_open_hours(
    db,
    venue,
    start_time: datetime,
    end_time: datetime,
) -> None:
    """Raise 400 if [start_time, end_time] falls outside the venue's open
    hours. Thin wrapper around :func:`_find_venue_open_hours_issue`."""
    issue = _find_venue_open_hours_issue(db, venue, start_time, end_time)
    if issue is not None:
        raise HTTPException(status_code=issue[0], detail=issue[1])


def _expand_weekly_slots(weekly_rows, tz, aware_start, aware_end):
    """Expand weekly_hours rows into concrete ``(open, close, row)`` ranges
    covering the days that [aware_start, aware_end] crosses, in ``tz``.

    Used by both the open-hours check and the per-slot booking-mode
    resolver. Returns ranges where ``row`` is the source ``VenueWeeklyHours``
    so callers can read its ``booking_mode``.
    """
    s_local = aware_start.astimezone(tz)
    e_local = aware_end.astimezone(tz)
    day_cursor = s_local.date()
    last_day = e_local.date()
    ranges: list[tuple[datetime, datetime, object]] = []
    while day_cursor <= last_day + timedelta(days=1):
        dow = day_cursor.weekday()
        for row in weekly_rows:
            if (
                row.day_of_week != dow
                or row.is_closed
                or row.open_time is None
                or row.close_time is None
            ):
                continue
            open_local = datetime.combine(day_cursor, row.open_time, tzinfo=tz)
            close_local = datetime.combine(day_cursor, row.close_time, tzinfo=tz)
            if close_local <= open_local:
                close_local = close_local + timedelta(days=1)
            ranges.append((open_local, close_local, row))
        day_cursor = day_cursor + timedelta(days=1)
    return ranges


def _resolve_effective_booking_mode(
    db,
    venue,
    start_time: datetime,
    end_time: datetime,
) -> VenueBookingMode:
    """Return the most restrictive booking_mode that applies to
    [start_time, end_time]. Considers every venue_weekly_hours slot that
    overlaps the window (in the popup's timezone); slots with NULL
    booking_mode contribute ``venue.booking_mode``. If no slot overlaps,
    returns ``venue.booking_mode``.

    Precedence: ``unbookable`` > ``approval_required`` > ``free``.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from sqlmodel import select

    from app.api.event_venue.models import VenueWeeklyHours
    from app.api.event_venue.router import _resolve_popup_timezone

    venue_default = VenueBookingMode(venue.booking_mode)

    weekly_rows = list(
        db.exec(
            select(VenueWeeklyHours).where(VenueWeeklyHours.venue_id == venue.id)
        ).all()
    )
    if not weekly_rows:
        return venue_default

    tz_name = _resolve_popup_timezone(db, venue.popup_id)
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")

    def _aware(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt

    s = _aware(start_time)
    e = _aware(end_time)

    expanded = _expand_weekly_slots(weekly_rows, tz, s, e)
    precedence = {
        VenueBookingMode.UNBOOKABLE: 3,
        VenueBookingMode.APPROVAL_REQUIRED: 2,
        VenueBookingMode.FREE: 1,
    }

    overlapping_modes: list[VenueBookingMode] = []
    for r_s, r_e, row in expanded:
        if r_s < e and r_e > s:
            overlapping_modes.append(
                VenueBookingMode(row.booking_mode)
                if row.booking_mode is not None
                else venue_default
            )

    if not overlapping_modes:
        return venue_default

    return max(overlapping_modes, key=precedence.__getitem__)


def _find_venue_availability_issue(
    db,
    venue_id: uuid.UUID,
    start_time: datetime,
    end_time: datetime,
    exclude_event_id: uuid.UUID | None = None,
    allow_unbookable: bool = False,
) -> tuple[int, str] | None:
    """Same gates as :func:`_check_venue_availability`, but returns
    ``(status_code, detail)`` instead of raising.

    Callers compose the ``HTTPException`` (or projection into a result
    schema) — the recurring caller in particular prefixes the detail with
    the offending occurrence's local label so a 409 says *which* day in
    the series clashed instead of just "Venue already booked". Returns
    ``None`` when the window is clean.

    ``allow_unbookable`` lets backoffice (admin) callers bypass the
    UNBOOKABLE check — the flag is a portal-facing restriction only. The
    open-hours and conflict gates still apply.
    """
    from app.api.event_venue.models import EventVenues

    venue = db.get(EventVenues, venue_id)
    if not venue:
        return (404, "Venue not found")
    effective_mode = _resolve_effective_booking_mode(db, venue, start_time, end_time)
    if not allow_unbookable and effective_mode == VenueBookingMode.UNBOOKABLE:
        return (409, "Venue is not bookable at the selected time")

    open_hours_issue = _find_venue_open_hours_issue(db, venue, start_time, end_time)
    if open_hours_issue is not None:
        return open_hours_issue

    window_start, window_end = crud.compute_booking_window(
        start_time,
        end_time,
        venue.setup_time_minutes,
        venue.teardown_time_minutes,
    )
    conflicts = crud.events_crud.find_venue_conflicts(
        db,
        venue_id=venue_id,
        window_start=window_start,
        window_end=window_end,
        exclude_event_id=exclude_event_id,
    )
    if conflicts:
        titles = ", ".join(e.title for e in conflicts[:3])
        return (409, f"Venue already booked (conflicts: {titles})")
    return None


def _check_venue_availability(
    db,
    venue_id: uuid.UUID,
    start_time: datetime,
    end_time: datetime,
    exclude_event_id: uuid.UUID | None = None,
    allow_unbookable: bool = False,
) -> None:
    """Raise 400/409 if the window is outside open hours or collides with
    an existing booking."""
    issue = _find_venue_availability_issue(
        db,
        venue_id=venue_id,
        start_time=start_time,
        end_time=end_time,
        exclude_event_id=exclude_event_id,
        allow_unbookable=allow_unbookable,
    )
    if issue is not None:
        raise HTTPException(status_code=issue[0], detail=issue[1])


VenueInfo = tuple[str | None, str | None, str | None]  # (title, location, image)


def _to_public(
    event,
    venue_map: dict[uuid.UUID, VenueInfo] | None = None,
    track_map: dict[uuid.UUID, str] | None = None,
) -> EventPublic:
    """Convert an Events row (or expanded pseudo-row) to EventPublic.

    Propagates the synthetic ``occurrence_id`` set by
    :func:`app.api.event.crud._clone_as_occurrence`.

    ``venue_map``/``track_map`` let callers pre-fetch venues/tracks in a
    single query and avoid N+1 when serializing a list.
    """
    # ``custom_location_name``/``custom_location_url`` live on EventBase and
    # are picked up automatically by ``model_validate`` — no extra plumbing.
    data = EventPublic.model_validate(event)
    occ = event.__dict__.get("_occurrence_id") if hasattr(event, "__dict__") else None
    updates: dict = {}
    if occ:
        updates["occurrence_id"] = occ
    if event.venue_id:
        if venue_map is not None and event.venue_id in venue_map:
            title, location, image = venue_map[event.venue_id]
            updates["venue_title"] = title
            updates["venue_location"] = location
            updates["venue_image_url"] = image
        elif venue_map is None and event.venue is not None:
            updates["venue_title"] = event.venue.title
            updates["venue_location"] = event.venue.location
            updates["venue_image_url"] = event.venue.image_url
    if event.track_id:
        if track_map is not None and event.track_id in track_map:
            updates["track_title"] = track_map[event.track_id]
        elif track_map is None and getattr(event, "track", None) is not None:
            updates["track_title"] = event.track.name
    if updates:
        data = data.model_copy(update=updates)
    return data


def _venue_map_for_events(db, events: list) -> dict[uuid.UUID, VenueInfo]:
    """Fetch ``(title, location, image_url)`` for all venue_ids referenced."""
    from sqlmodel import select

    from app.api.event_venue.models import EventVenues

    venue_ids = {e.venue_id for e in events if e.venue_id}
    if not venue_ids:
        return {}
    rows = db.exec(select(EventVenues).where(EventVenues.id.in_(venue_ids))).all()
    return {v.id: (v.title, v.location, v.image_url) for v in rows}


def _track_map_for_events(db, events: list) -> dict[uuid.UUID, str]:
    """Fetch track names for all track_ids referenced."""
    from sqlmodel import select

    from app.api.track.models import Tracks

    track_ids = {e.track_id for e in events if e.track_id}
    if not track_ids:
        return {}
    rows = db.exec(select(Tracks).where(Tracks.id.in_(track_ids))).all()
    return {t.id: t.name for t in rows}


def _effective_max_participant(
    venue,
    requested: int | None,
    *,
    clamp: bool = False,
) -> int | None:
    """Default (and optionally clamp) an event's capacity to its venue's.

    ``None`` means the organizer left capacity unset; on a capacity-bound
    venue that must not mean unlimited RSVPs (a 10-seat room collected 39
    registrations this way). Venues without a configured capacity leave the
    requested value untouched. ``clamp`` additionally caps explicit values
    that exceed the venue — used by portal edits, which (unlike portal
    creation) have no approval gate for over-capacity requests.
    """
    if venue is None or not venue.capacity:
        return requested
    if requested is None:
        return venue.capacity
    if clamp and requested > venue.capacity:
        return venue.capacity
    return requested


def _check_event_within_popup_window(
    popup,
    *,
    start_time: datetime,
    end_time: datetime,
    timezone: str | None = None,
) -> None:
    """Reject events that fall outside the popup's [start_date, end_date].

    Both popup bounds are optional — only enforced when set. Popup dates are
    calendar days in the gathering's own timezone (``timezone``; UTC when it
    has none); event times without tzinfo are treated as UTC.

    `end_date` is an inclusive calendar day, so events ending anywhere on
    that local day are accepted — i.e. the effective upper bound is the start
    of the next local day. Used by portal-facing endpoints; backoffice/admin
    paths are not restricted.
    """
    if popup is None:
        return
    start_bound = getattr(popup, "start_date", None)
    end_bound = getattr(popup, "end_date", None)

    def _aware(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt

    if start_bound is not None and _aware(start_time) < start_of_day(
        start_bound, timezone
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Event must start on or after the popup's start date "
                f"({start_bound.isoformat()})."
            ),
        )
    if end_bound is not None and _aware(end_time) > end_of_day(end_bound, timezone):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Event must end on or before the popup's end date "
                f"({end_bound.isoformat()})."
            ),
        )


def _format_occurrence_label(occ_start: datetime, timezone: str) -> str:
    """Render an occurrence start as ``"Mon Jun 8 09:00 PDT"`` in the
    event's local tz.

    Avoids ``%a``/``%b`` ``strftime`` (locale-dependent on Windows) so the
    output is stable across hosts. Naive datetimes are treated as UTC;
    unknown IANA names fall back to UTC.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if occ_start.tzinfo is None:
        occ_start = occ_start.replace(tzinfo=UTC)
    try:
        tz = ZoneInfo(timezone or "UTC")
    except ZoneInfoNotFoundError:
        tz = UTC
    local = occ_start.astimezone(tz)
    weekday = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[local.weekday()]
    month = (
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    )[local.month - 1]
    abbr = local.tzname() or ""
    return f"{weekday} {month} {local.day} {local.strftime('%H:%M')} {abbr}".rstrip()


def _decorate_recurrence_detail(code: int, detail: str, label: str) -> str:
    """Prefix a per-occurrence error detail with its local label.

    For the common 409 booking-conflict case we splice the label *inside*
    the existing message so it reads
    ``"Venue already booked on <label> (conflicts: …)"`` rather than
    burying the date in a leading sentence. Other 4xx variants get a
    leading ``"On <label>: …"`` (with lowercase first letter).
    """
    if not detail:
        return detail
    if code == 409 and detail.startswith("Venue already booked ("):
        return detail.replace(
            "Venue already booked",
            f"Venue already booked on {label}",
            1,
        )
    return f"On {label}: " + detail[0].lower() + detail[1:]


def _check_recurrence_conflicts(
    db,
    *,
    venue_id: uuid.UUID | None,
    start_time: datetime,
    end_time: datetime,
    rrule_str: str | None,
    exdates: list | None,
    exclude_event_id: uuid.UUID | None = None,
    timezone: str = "UTC",
    allow_unbookable: bool = False,
) -> list[datetime]:
    """For recurring events, expand each instance and run the anti-overlap
    venue check. Bails out on first conflict with 409.

    ``exdates`` may be ``None`` / empty. For one-offs (``rrule_str`` falsy)
    only the base window is checked via :func:`_check_venue_availability`.
    """
    if venue_id is None:
        return []
    if not rrule_str:
        _check_venue_availability(
            db,
            venue_id=venue_id,
            start_time=start_time,
            end_time=end_time,
            exclude_event_id=exclude_event_id,
            allow_unbookable=allow_unbookable,
        )
        return []

    try:
        rule = parse_rrule(rrule_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid RRULE: {exc}")
    if rule is None:
        _check_venue_availability(
            db,
            venue_id=venue_id,
            start_time=start_time,
            end_time=end_time,
            exclude_event_id=exclude_event_id,
            allow_unbookable=allow_unbookable,
        )
        return []

    duration = end_time - start_time
    occurrences = expand(
        dtstart=start_time,
        rule=rule,
        exdates=list(exdates or []),
        max_occurrences=DEFAULT_MAX_OCCURRENCES,
        timezone=timezone,
    )
    if not occurrences:
        raise HTTPException(
            status_code=400,
            detail="Recurrence expands to zero occurrences",
        )
    closed_starts = crud.closed_occurrence_starts(
        db,
        venue_id=venue_id,
        starts=occurrences,
        duration=duration,
    )
    for occ_start in occurrences:
        occurrence_key = (
            occ_start.replace(tzinfo=UTC)
            if occ_start.tzinfo is None
            else occ_start.astimezone(UTC)
        ).replace(tzinfo=None)
        if occurrence_key in closed_starts:
            continue
        issue = _find_venue_availability_issue(
            db,
            venue_id=venue_id,
            start_time=occ_start,
            end_time=occ_start + duration,
            exclude_event_id=exclude_event_id,
            allow_unbookable=allow_unbookable,
        )
        if issue is None:
            continue
        code, detail = issue
        label = _format_occurrence_label(occ_start, timezone)
        raise HTTPException(
            status_code=code,
            detail=_decorate_recurrence_detail(code, detail, label),
        )
    return [
        occ_start
        for occ_start in occurrences
        if (
            occ_start.replace(tzinfo=UTC)
            if occ_start.tzinfo is None
            else occ_start.astimezone(UTC)
        ).replace(tzinfo=None)
        in closed_starts
    ]


def _ics_utc_stamp(dt: datetime) -> str:
    """Format a datetime as an RFC-5545 UTC stamp ('...Z').

    Treats naive values as already-UTC for defense-in-depth, but the schema
    validator now rejects naive inputs so this branch should only trigger for
    legacy rows.
    """
    if dt.tzinfo is None:
        return dt.strftime("%Y%m%dT%H%M%SZ")
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _ics_vevent_lines(
    event, dtstamp: str, *, include_recurrence: bool = False, public: bool = False
) -> list[str]:
    """Render one VEVENT block as RFC-5545 lines.

    ``public`` drops what the anonymous public calendar JSON deliberately
    omits (``content`` and ``meeting_url``) so the subscription feed does not
    leak them; LOCATION falls back to the custom location name.

    ``include_recurrence`` emits RRULE/EXDATE so a recurring master expands
    natively in the subscriber's calendar — used by the popup feed. The
    single-event download leaves it off so it adds just that one instance.
    """
    summary = (event.title or "").replace("\n", " ").replace(",", r"\,")
    description = (
        "" if public else (event.content or "").replace("\n", r"\n").replace(",", r"\,")
    )
    location = (
        (event.custom_location_name or "") if public else (event.meeting_url or "")
    )

    lines: list[str] = [
        "BEGIN:VEVENT",
        f"UID:{event.id}@edgeos",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART:{_ics_utc_stamp(event.start_time)}",
        f"DTEND:{_ics_utc_stamp(event.end_time)}",
        f"SUMMARY:{summary}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{description}")
    if location:
        lines.append(f"LOCATION:{location}")
    if include_recurrence and getattr(event, "rrule", None):
        lines.append(f"RRULE:{event.rrule}")
        # recurrence_exdates is a JSONB array, so values arrive as ISO strings.
        exdates = [
            datetime.fromisoformat(d) if isinstance(d, str) else d
            for d in getattr(event, "recurrence_exdates", None) or []
        ]
        if exdates:
            lines.append(f"EXDATE:{','.join(_ics_utc_stamp(d) for d in exdates)}")
    lines.append(
        "STATUS:CANCELLED"
        if event.status == EventStatus.CANCELLED
        else "STATUS:CONFIRMED"
    )
    lines.append("END:VEVENT")
    return lines


def _render_ics(event) -> str:
    """Render a minimal, RFC-5545-compliant VCALENDAR string for one event.

    The UID MUST match the one the iTIP path emits (``{event.id}@edgeos`` —
    see ``app/services/ical.build_event_ics``). Calendars key entries on UID:
    if the "Add to calendar" download used a different UID than the
    invitation / RSVP email, the user would end up with TWO separate entries
    for the same event, and a later organiser CANCEL (which targets the iTIP
    UID) could only ever remove one of them — leaving the downloaded copy
    stranded on their calendar. Keeping a single UID makes the download and
    the emailed invite the same entry, so a cancellation reconciles it.
    """
    dtstamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//EdgeOS//Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        *_ics_vevent_lines(event, dtstamp),
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


def _render_ics_feed(calendar_name: str, events: list) -> str:
    """Render a VCALENDAR feed of many events (the popup subscription feed).

    Recurring masters carry their RRULE so the calendar app expands them and
    stays in sync. REFRESH-INTERVAL / X-PUBLISHED-TTL hint a 1h poll.
    """
    dtstamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = (calendar_name or "Events").replace("\n", " ").replace(",", r"\,")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//EdgeOS//Events//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{name}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    for event in events:
        lines.extend(
            _ics_vevent_lines(event, dtstamp, include_recurrence=True, public=True)
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _invitation_visible_to_human(
    event, human_id: uuid.UUID, invitation_human_ids: Iterable[uuid.UUID]
) -> bool:
    """A private event is only visible to owner + explicitly invited humans."""
    if event.owner_id == human_id:
        return True
    return human_id in invitation_human_ids


# ---------------------------------------------------------------------------
# Public calendar (anonymous)
# ---------------------------------------------------------------------------


def _calendar_publicize(
    event,
    venue_map: dict[uuid.UUID, VenueInfo] | None,
    track_map: dict[uuid.UUID, str] | None,
) -> EventPublicCalendarItem:
    """Project an Events row (or expanded pseudo-row) into the narrow
    public calendar schema.

    Never reads / forwards sensitive fields (``meeting_url``, ``content``,
    ``owner_id``, ``tenant_id``) regardless of what ``EventPublic`` would
    have exposed — the public schema simply does not have those fields.
    """
    venue_title = None
    venue_location = None
    venue_image_url = None
    if event.venue_id:
        if venue_map is not None and event.venue_id in venue_map:
            venue_title, venue_location, venue_image_url = venue_map[event.venue_id]
        elif venue_map is None and getattr(event, "venue", None) is not None:
            venue_title = event.venue.title
            venue_location = event.venue.location
            venue_image_url = event.venue.image_url

    track_title = None
    if event.track_id:
        if track_map is not None and event.track_id in track_map:
            track_title = track_map[event.track_id]
        elif track_map is None and getattr(event, "track", None) is not None:
            track_title = event.track.name

    occurrence_id = (
        event.__dict__.get("_occurrence_id") if hasattr(event, "__dict__") else None
    )

    return EventPublicCalendarItem(
        id=event.id,
        title=event.title,
        start_time=event.start_time,
        end_time=event.end_time,
        timezone=event.timezone,
        kind=event.kind,
        cover_url=event.cover_url,
        max_participant=event.max_participant,
        tags=list(event.tags or []),
        highlighted=bool(event.highlighted),
        host_display_name=event.host_display_name,
        rrule=event.rrule,
        recurrence_master_id=event.recurrence_master_id,
        occurrence_id=occurrence_id,
        venue_id=event.venue_id,
        venue_title=venue_title,
        venue_location=venue_location,
        venue_image_url=venue_image_url,
        custom_location_name=event.custom_location_name,
        track_id=event.track_id,
        track_title=track_title,
    )


@router.get(
    "/public/calendar",
    response_model=EventPublicCalendarResponse,
    dependencies=[
        Depends(
            RateLimit(limit=120, window_sec=60, key_prefix="rl:events-public-calendar")
        ),
    ],
)
def list_public_calendar(
    db: SessionDep,
    tenant: PublicTenant,
    popup_slug: str,
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    search: str | None = None,
    tags: list[str] | None = Query(default=None),
    track_ids: list[uuid.UUID] | None = Query(default=None),
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 200,
) -> EventPublicCalendarResponse:
    """Anonymous calendar feed for a popup.

    Tenant is resolved from Origin/Referer (or X-Tenant-Id as last
    resort). The popup is looked up by ``popup_slug`` and validated
    against the resolved tenant so a slug from a sibling tenant can't
    leak events here.

    Returned events are restricted server-side to ``status=published``
    and ``visibility=public`` — cancelled, draft, pending-approval,
    rejected, private and unlisted events are filtered out. The
    response shape is intentionally narrower than ``EventPublic`` so
    sensitive fields (``meeting_url``, ``content``, owner/tenant ids)
    cannot be returned even by accident.
    """
    from sqlmodel import select

    from app.api.event_settings.crud import event_settings_crud
    from app.api.popup.crud import popups_crud
    from app.api.popup.status import is_popup_ended
    from app.api.track.models import Tracks
    from app.services.calendar_access import is_calendar_public

    popup = popups_crud.get_by_slug(db, popup_slug)
    # Active and ended popups whose organizer left the calendar open to anyone.
    if not popup or popup.tenant_id != tenant.id or not is_calendar_public(popup):
        # Opaque 404 — never confirm sibling-tenant popups exist.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Popup not found"
        )

    settings = event_settings_crud.get_by_popup_id(db, popup.id)
    timezone = settings.timezone if settings else "UTC"

    # A public calendar must also work before and after the gathering, not
    # just in the next 180 days. Popup dates are calendar days; interpret
    # them in the gathering's timezone.
    # Explicit query bounds retain their existing instant-based semantics.
    if start_after is None and start_before is None:
        tz = ZoneInfo(timezone)
        if popup.start_date:
            start_after = datetime.combine(popup.start_date, datetime.min.time(), tz)
        if popup.end_date:
            start_before = datetime.combine(
                popup.end_date + timedelta(days=1), datetime.min.time(), tz
            ) - timedelta(microseconds=1)
        # Bound open-ended recurrence expansion without excluding dated
        # gatherings merely because they are far in the past or future.
        if start_after is not None and start_before is None:
            start_before = start_after + timedelta(days=181)
        elif start_before is not None and start_after is None:
            start_after = start_before - timedelta(days=181)

    # Supported rules emit at most one occurrence per day. A bounded
    # gathering can exceed the usual 100-occurrence soft cap; expand its
    # whole schedule while retaining expand()'s global hard safety cap.
    max_occurrences = DEFAULT_MAX_OCCURRENCES
    if start_after is not None and start_before is not None:
        start_utc = (
            start_after.replace(tzinfo=UTC)
            if start_after.tzinfo is None
            else start_after.astimezone(UTC)
        )
        end_utc = (
            start_before.replace(tzinfo=UTC)
            if start_before.tzinfo is None
            else start_before.astimezone(UTC)
        )
        max_occurrences = max(max_occurrences, (end_utc - start_utc).days + 2)

    events, total = crud.events_crud.find_by_popup(
        db,
        popup_id=popup.id,
        skip=skip,
        limit=limit,
        event_status=EventStatus.PUBLISHED,
        visibility=EventVisibility.PUBLIC,
        exclude_statuses=[EventStatus.CANCELLED],
        start_after=start_after,
        start_before=start_before,
        search=search,
        tags=tags,
        track_ids=track_ids,
        expand_occurrences=True,
        max_occurrences=max_occurrences,
    )

    venue_map = _venue_map_for_events(db, events)
    track_map = _track_map_for_events(db, events)

    placeholder_url = settings.placeholder_url if settings else None
    # Distinct tags actually present on the popup's published+public events,
    # not the curated ``event_settings.allowed_tags`` list — creators can use
    # tags outside that list, and the filter must surface them.
    allowed_tags = crud.events_crud.list_distinct_tags(
        db, popup_id=popup.id, only_published_public=True
    )

    track_rows = list(db.exec(select(Tracks).where(Tracks.popup_id == popup.id)).all())
    allowed_tracks = [EventCalendarTrack(id=t.id, name=t.name) for t in track_rows]

    return EventPublicCalendarResponse(
        results=[_calendar_publicize(e, venue_map, track_map) for e in events],
        meta=EventCalendarMeta(
            allowed_tags=allowed_tags,
            allowed_tracks=allowed_tracks,
            timezone=timezone,
            popup_id=popup.id,
            popup_slug=popup.slug,
            popup_name=popup.name,
            popup_start_date=popup.start_date,
            popup_end_date=popup.end_date,
            popup_ended=is_popup_ended(popup, timezone=timezone),
            placeholder_url=placeholder_url,
        ),
        paging=Paging(offset=skip, limit=limit, total=total),
    )


_SHARE_DESCRIPTION_MAX = 200


def _share_description(event) -> str | None:
    """Derive a short plaintext snippet from ``event.content`` for share previews.

    Strips HTML tags and the most common Markdown syntax, collapses
    whitespace, and truncates to ~200 chars on a word boundary. Returns
    ``None`` when there is no usable text.
    """
    raw = (event.content or "").strip()
    if not raw:
        return None
    # Drop HTML tags, then strip lightweight Markdown markers (headings,
    # emphasis, list bullets, links -> keep the link text). Whitespace is
    # collapsed last so newlines from the original markup don't survive.
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"[#>*_`~]+", " ", text)
    text = re.sub(r"^\s*[-+]\s+", " ", text, flags=re.MULTILINE)  # list bullets
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    if len(text) <= _SHARE_DESCRIPTION_MAX:
        return text
    truncated = text[:_SHARE_DESCRIPTION_MAX].rsplit(" ", 1)[0].rstrip()
    return f"{truncated or text[:_SHARE_DESCRIPTION_MAX].rstrip()}…"


@router.get(
    "/public/events/{event_id}/share",
    response_model=EventShareMeta,
    dependencies=[
        Depends(
            RateLimit(limit=120, window_sec=60, key_prefix="rl:events-public-share")
        ),
    ],
)
def get_public_event_share_meta(
    event_id: uuid.UUID,
    db: SessionDep,
    tenant: PublicTenant,
) -> EventShareMeta:
    """Unauthenticated event metadata for social/OpenGraph share previews.

    Social crawlers (WhatsApp, Facebook, X, Slack, iMessage) send no JWT, so
    this route is intentionally public. It exposes only the title, a short
    plaintext snippet and a cover image — never ``meeting_url`` or any other
    sensitive field.

    Tenant is resolved from Origin/Referer (or ``X-Tenant-Id`` as last resort).
    Only ``published`` events with ``public`` or ``unlisted`` visibility that
    belong to the resolved tenant and to a popup with a public calendar are
    returned; everything else (draft, private, unpublished popup, calendar
    not public, sibling-tenant) gets an opaque 404 so the route can't be used to
    probe for events.
    """
    from app.api.event_settings.crud import event_settings_crud
    from app.api.popup.crud import popups_crud
    from app.services.calendar_access import is_calendar_public

    event = crud.events_crud.get(db, event_id)
    popup = popups_crud.get(db, event.popup_id) if event else None
    allowed = {EventVisibility.PUBLIC, EventVisibility.UNLISTED}
    if (
        not event
        or event.tenant_id != tenant.id
        or event.status != EventStatus.PUBLISHED
        or event.visibility not in allowed
        or popup is None
        or not is_calendar_public(popup)
    ):
        # Opaque 404 — never confirm a draft/private/sibling-tenant event exists.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )

    # Image fallback chain mirrors the portal detail page (page.tsx ~line 440):
    # event cover -> venue photo -> popup placeholder.
    venue_image_url = event.venue.image_url if event.venue_id and event.venue else None
    settings = event_settings_crud.get_by_popup_id(db, event.popup_id)
    image_url = (
        event.cover_url
        or venue_image_url
        or (settings.placeholder_url if settings else None)
    )

    return EventShareMeta(
        id=event.id,
        title=event.title,
        description=_share_description(event),
        image_url=image_url,
    )


@router.get(
    "/public/calendar.ics",
    dependencies=[
        Depends(RateLimit(limit=120, window_sec=60, key_prefix="rl:events-public-ics")),
    ],
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Public iCalendar feed",
            "content": {"text/calendar": {"schema": {"type": "string"}}},
        }
    },
)
def public_calendar_ics(
    db: SessionDep,
    popup_id: uuid.UUID,
) -> Response:
    """Anonymous iCalendar subscription feed of a popup's public events.

    Served by ``popup_id`` (globally unique) so calendar apps — which fetch
    the feed without Origin/Referer — can subscribe without tenant
    resolution. Only ``published`` + ``visibility=public`` events are
    included, matching the public calendar; recurring masters carry their
    RRULE so the subscription stays in sync.
    """
    from app.api.popup.crud import popups_crud
    from app.api.popup.status import is_popup_open
    from app.services.calendar_access import is_calendar_public

    popup = popups_crud.get(db, popup_id)
    # Active and not past its last day, like the stored status used to say.
    if not popup or not is_popup_open(popup) or not is_calendar_public(popup):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Popup not found"
        )

    events, _ = crud.events_crud.find_by_popup(
        db,
        popup_id=popup.id,
        skip=0,
        limit=1000,
        event_status=EventStatus.PUBLISHED,
        visibility=EventVisibility.PUBLIC,
        exclude_statuses=[EventStatus.CANCELLED],
    )
    ics = _render_ics_feed(f"{popup.name} — Events", events)
    # attachment so the portal's "Download .ics" link saves a file even
    # cross-origin; calendar apps ignore this header when subscribing.
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{popup.slug or "events"}.ics"',
            "Cache-Control": "public, max-age=3600",
        },
    )


# ---------------------------------------------------------------------------
# Backoffice endpoints (user token)
# ---------------------------------------------------------------------------


@router.get("", response_model=ListModel[EventPublic])
def list_events(
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    popup_id: uuid.UUID | None = None,
    event_status: EventStatus | None = None,
    exclude_statuses: list[EventStatus] | None = Query(default=None),
    visibility: EventVisibility | None = None,
    kind: str | None = None,
    venue_id: uuid.UUID | None = None,
    location_kind: str | None = None,
    track_ids: list[uuid.UUID] | None = Query(default=None),
    owner_id: uuid.UUID | None = None,
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    include_outside_window: bool = False,
    search: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[EventPublic]:
    """List events with optional filters (backoffice).

    ``location_kind`` narrows results to events without a ``venue_id``:
    - ``"custom"``  → events with a ``custom_location_name`` set.
    - ``"meeting"`` → online-only events (no venue, no custom location).

    ``visibility`` narrows to a single visibility (public | unlisted | private).

    ``owner_id`` filters to events created by a specific host (the Human
    referenced by ``Events.owner_id``).
    """
    if popup_id:
        events, total = crud.events_crud.find_by_popup(
            db,
            popup_id=popup_id,
            skip=skip,
            limit=limit,
            event_status=event_status,
            exclude_statuses=exclude_statuses,
            visibility=visibility,
            kind=kind,
            venue_id=venue_id,
            location_kind=location_kind,
            track_ids=track_ids,
            owner_id=owner_id,
            start_after=start_after,
            start_before=start_before,
            include_outside_window=include_outside_window,
            search=search,
        )
    else:
        events, total = crud.events_crud.find(
            db,
            skip=skip,
            limit=limit,
            search=search,
            search_fields=["title"],
        )

    venue_map = _venue_map_for_events(db, events)
    track_map = _track_map_for_events(db, events)
    from app.api.event_participant.crud import event_participants_crud

    occurrence_counts = event_participants_crud.count_active_for_events(
        db, [e.id for e in events]
    )
    # Mirrors ``find_by_popup``'s ``want_expansion``: a date window expands
    # each series into one row per date, so each row counts only its date.
    per_date = popup_id is not None and (
        start_after is not None or start_before is not None
    )
    event_totals: dict[uuid.UUID, int] = {}
    for (event_id, _occurrence_start), count in occurrence_counts.items():
        event_totals[event_id] = event_totals.get(event_id, 0) + count
    return ListModel[EventPublic](
        results=[
            _to_public(e, venue_map, track_map).model_copy(
                update={
                    "attendee_count": _attendee_count(
                        e, occurrence_counts, event_totals, per_date=per_date
                    )
                }
            )
            for e in events
        ],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


def _attendee_count(
    event,
    occurrence_counts: dict[tuple[uuid.UUID, datetime | None], int],
    event_totals: dict[uuid.UUID, int],
    *,
    per_date: bool,
) -> int:
    """An event list row's active RSVP count.

    When the list is expanded (``per_date``), every row of a series (the
    master's own first date and each occurrence clone, which carries the
    master's id) counts only the RSVPs for its own ``start_time``. Summing
    the series instead showed the series total on every date. Otherwise a row
    counts all of its RSVPs, like the detail page: an unexpanded master stands
    for the whole series, and one-offs and detached children register with no
    occurrence_start.
    """
    if per_date and event.rrule:
        return occurrence_counts.get((event.id, event.start_time), 0)
    return event_totals.get(event.id, 0)


@router.get("/hosts", response_model=list[EventHostOption])
def list_event_hosts(
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    popup_id: uuid.UUID,
) -> list[EventHostOption]:
    """List distinct event hosts for a popup (backoffice creator filter).

    Returns the Humans referenced by ``Events.owner_id`` so the events list can
    offer a "filter by creator" picker. Events whose owner is not a human are
    omitted (they have no host to filter by).
    """
    hosts = crud.events_crud.list_distinct_hosts(db, popup_id=popup_id)
    return [EventHostOption(id=h.id, name=h.full_name, email=h.email) for h in hosts]


@router.get("/{event_id}", response_model=EventPublic)
def get_event(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    return _with_collaborators(db, _to_public(event), event, include_email=True)


@router.get("/{event_id}/series-summary", response_model=EventSeriesSummary)
def get_event_series_summary(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    token_payload: CallerToken,
) -> EventSeriesSummary:
    """Read scheduled dates and RSVP counts for the backoffice series view.

    Uses the gathering date range and resolves detached children to their
    master. This projection never changes event details or registrations.
    """
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    ensure_api_key_popup(token_payload, event.popup_id)
    master = (
        crud.events_crud.get(db, event.recurrence_master_id)
        if event.recurrence_master_id
        else event
    )
    if (
        not master
        or master.tenant_id != event.tenant_id
        or master.popup_id != event.popup_id
    ):
        raise HTTPException(404, "Series not found")
    ensure_api_key_popup(token_payload, master.popup_id)
    return build_series_summary(db, master)


# ---------------------------------------------------------------------------
# Admin notes — staff-only free-text notes, isolated from the event payload so
# they never leak to portal humans or the public calendar. Open to ANY
# backoffice user (all roles), unlike the admin-gated event write endpoints.
# ---------------------------------------------------------------------------


@router.get("/{event_id}/admin-notes", response_model=EventAdminNotes)
def get_event_admin_notes(
    event_id: uuid.UUID,
    db: TenantSession,
    _: CurrentUser,
) -> EventAdminNotes:
    """Read an event's staff-only notes (any backoffice user)."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    return EventAdminNotes(notes=event.admin_notes)


@router.put("/{event_id}/admin-notes", response_model=EventAdminNotes)
def update_event_admin_notes(
    event_id: uuid.UUID,
    payload: EventAdminNotes,
    db: TenantSession,
    _: CurrentOperator,
) -> EventAdminNotes:
    """Set an event's staff-only notes (requires events write access)."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    event.admin_notes = payload.notes
    db.add(event)
    db.commit()
    db.refresh(event)
    return EventAdminNotes(notes=event.admin_notes)


@router.put("/{event_id}/attendance-mode", response_model=EventPublic)
def update_event_attendance_mode(
    event_id: uuid.UUID,
    body: EventAttendanceModeUpdate,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    """Choose how attendance is taken (backoffice); see ``set_attendance_mode``."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return _apply_attendance_mode(
        db, event, body.attendance_mode, actor_from_user(current_user)
    )


@router.post("", response_model=EventPublic, status_code=status.HTTP_201_CREATED)
def create_event(
    event_in: EventCreate,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    from app.api.event.models import Events
    from app.api.human.crud import humans_crud
    from app.api.popup.crud import popups_crud
    from app.api.shared.enums import UserRole

    popup = popups_crud.get(db, event_in.popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Popup not found"
        )

    rrule_str = format_rrule(event_in.recurrence) if event_in.recurrence else None
    skipped_closed_occurrences: list[datetime] = []

    if event_in.venue_id is not None:
        skipped_closed_occurrences = _check_recurrence_conflicts(
            db,
            venue_id=event_in.venue_id,
            start_time=event_in.start_time,
            end_time=event_in.end_time,
            rrule_str=rrule_str,
            exdates=None,
            timezone=event_in.timezone,
            allow_unbookable=True,
        )

    # Groups-rework: validate group_id rules (T-gr-036..T-gr-038).
    # Admin path: creator_human_id=None skips the membership check.
    _validate_group_event_rules(
        db,
        group_id=event_in.group_id,
        event_invitations_provided=False,
        creator_human_id=None,
        popup_id=event_in.popup_id,
    )

    tenant_id = (
        popup.tenant_id
        if current_user.role == UserRole.SUPERADMIN
        else current_user.tenant_id
    )

    event_data = event_in.model_dump()
    event_data.pop("recurrence", None)
    # Defense-in-depth: the schema validator already rejects venue+custom
    # collisions, but if either side is set we still null out the other so
    # downstream code never sees both populated.
    if event_data.get("custom_location_name"):
        event_data["venue_id"] = None
    elif event_data.get("venue_id") is not None:
        event_data["custom_location_name"] = None
        event_data["custom_location_url"] = None
    event_data["rrule"] = rrule_str
    event_data["tenant_id"] = tenant_id
    # Map the event owner to the Human sharing the admin's email in this tenant
    # (creating one if absent) so it resolves a real creator and the host can
    # edit it from the portal. Admin Users live in a separate table from Humans,
    # so using ``current_user.id`` (a Users id) would leave the event ownerless
    # ("Unknown" in the UI) and uneditable through the portal's owner check.
    first_name, _, last_name = (current_user.full_name or "").strip().partition(" ")
    owner = humans_crud.get_or_create_by_email(
        db,
        email=current_user.email,
        tenant_id=tenant_id,
        default_first_name=first_name or None,
        default_last_name=last_name.strip() or None,
    )
    event_data["owner_id"] = owner.id

    # Admin-created events trust the requested status — picking "published"
    # in the backoffice publishes immediately, even when the venue is
    # ``approval_required`` or the requested capacity exceeds the venue's.
    # The portal create endpoint still enforces its own approval gate for
    # non-admin submissions.

    # Capacity left empty defaults to the venue's (the backoffice field
    # already promises "leave empty to use the venue capacity"). Explicit
    # admin values are trusted, even above the venue's.
    if (
        event_data.get("venue_id") is not None
        and event_data.get("max_participant") is None
    ):
        from app.api.event_venue import crud as venue_crud

        venue = venue_crud.event_venues_crud.get(db, event_data["venue_id"])
        event_data["max_participant"] = _effective_max_participant(venue, None)

    event = Events(**event_data)

    db.add(event)
    db.commit()
    db.refresh(event)

    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.CREATED,
        actor=actor_from_user(current_user),
    )

    response = _with_collaborators(db, _to_public(event), event, include_email=True)
    if skipped_closed_occurrences:
        labels = [
            _format_occurrence_label(occurrence, event.timezone)
            for occurrence in skipped_closed_occurrences
        ]
        response.warnings = [
            "No occurrence was scheduled on venue-closed dates: " + ", ".join(labels)
        ]
    return response


@router.patch("/{event_id}", response_model=EventPublic)
def update_event(
    event_id: uuid.UUID,
    event_in: EventAdminUpdate,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )

    audit_before = build_event_snapshot(db, event)

    new_venue_id = (
        event_in.venue_id if event_in.venue_id is not None else event.venue_id
    )
    new_start = event_in.start_time or event.start_time
    new_end = event_in.end_time or event.end_time
    if new_end < new_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must not be before start_time",
        )
    recurrence_touched = "recurrence" in event_in.model_fields_set
    new_rrule = event.rrule
    new_exdates = list(event.recurrence_exdates or [])
    if recurrence_touched:
        if event.recurrence_master_id is not None:
            raise HTTPException(
                status_code=400,
                detail="Cannot set a recurrence rule on a detached occurrence",
            )
        new_rrule = format_rrule(event_in.recurrence) if event_in.recurrence else None
        if new_rrule != event.rrule:
            new_exdates = []

    timing_or_venue_changed = (
        event_in.venue_id is not None
        or event_in.start_time is not None
        or event_in.end_time is not None
    )
    if new_venue_id is not None and (timing_or_venue_changed or recurrence_touched):
        _check_recurrence_conflicts(
            db,
            venue_id=new_venue_id,
            start_time=new_start,
            end_time=new_end,
            rrule_str=new_rrule,
            exdates=new_exdates,
            exclude_event_id=event.id,
            timezone=event_in.timezone or event.timezone,
            allow_unbookable=True,
        )

    # Transition: switching to a venue clears any prior custom location, and
    # switching to a custom location clears the prior venue. Rebuild via the
    # dump dict so the cleared fields are tracked as set (CRUD.update relies
    # on ``exclude_unset=True``).
    patch_dict = event_in.model_dump(exclude_unset=True, exclude={"recurrence"})
    if patch_dict.get("venue_id") is not None:
        patch_dict["custom_location_name"] = None
        patch_dict["custom_location_url"] = None
    elif patch_dict.get("custom_location_name") is not None:
        patch_dict["venue_id"] = None

    # When the venue or capacity is touched and capacity ends up unset,
    # default it to the venue's. Explicit admin values are trusted.
    if "venue_id" in patch_dict or "max_participant" in patch_dict:
        effective_venue_id = patch_dict.get("venue_id", event.venue_id)
        requested = patch_dict.get("max_participant", event.max_participant)
        if effective_venue_id is not None and requested is None:
            from app.api.event_venue import crud as venue_crud

            venue = venue_crud.event_venues_crud.get(db, effective_venue_id)
            capped = _effective_max_participant(venue, None)
            if capped is not None:
                patch_dict["max_participant"] = capped

    event_in = EventUpdate(**patch_dict)

    before = {
        "title": event.title,
        "start_time": event.start_time,
        "end_time": event.end_time,
        "venue_id": event.venue_id,
        "content": event.content,
        "custom_location_name": event.custom_location_name,
        "custom_location_url": event.custom_location_url,
        "meeting_url": event.meeting_url,
        "timezone": event.timezone,
        "rrule": event.rrule,
        "recurrence_exdates": event.recurrence_exdates,
    }
    # All validation has succeeded. Persist recurrence in the same commit as
    # the other fields, after capturing the old calendar/audit state.
    if recurrence_touched:
        event.rrule = new_rrule
        event.recurrence_exdates = new_exdates
    updated = crud.events_crud.update(db, event, event_in)

    if _event_calendar_fields_changed(before, updated):
        run_async(_bump_and_dispatch_itip_update, db, updated, before=before)

    audit_after = build_event_snapshot(db, updated)
    if recurrence_touched:
        # Recurrence is not part of EventUpdate's generic audit snapshot.
        audit_before.update(
            rrule=before["rrule"], recurrence_exdates=before["recurrence_exdates"]
        )
        audit_after.update(
            rrule=updated.rrule,
            recurrence_exdates=list(updated.recurrence_exdates or []),
        )
    record_event_audit(
        db,
        event=updated,
        action=EventAuditAction.UPDATED,
        actor=actor_from_user(current_user),
        snapshot=audit_after,
        changes=compute_changes(audit_before, audit_after),
    )

    return _with_collaborators(db, _to_public(updated), updated, include_email=True)


@router.post("/{event_id}/cancel", response_model=EventPublic)
def cancel_event(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if event.status == EventStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Event is already cancelled"
        )

    cancel_update = EventUpdate(status=EventStatus.CANCELLED)
    updated = crud.events_crud.update(db, event, cancel_update)
    run_async(_bump_and_dispatch_itip_cancel, db, updated)
    # Cancel the RSVPs themselves (after dispatch, so attendees still get the
    # iTIP CANCEL): otherwise a later re-publish would resurface stale
    # registrations even though their calendar entry was removed.
    from app.api.event_participant.crud import event_participants_crud

    event_participants_crud.cancel_all_for_event(db, updated.id)
    record_event_audit(
        db,
        event=updated,
        action=EventAuditAction.CANCELLED,
        actor=actor_from_user(current_user),
    )
    return _to_public(updated)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> None:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    # Send CANCEL to every attendee *before* we drop the row so they get a
    # clean tombstone in their calendar.
    try:
        run_async(_bump_and_dispatch_itip_cancel, db, event)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("iTIP CANCEL on event delete {} failed: {}", event_id, exc)
    # Stage the audit row *before* dropping the row, while the event (and its
    # tenant/popup/title) is still readable, but atomically (commit=False): the
    # delete's commit flushes both, so a failed delete leaves no orphan log.
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.DELETED,
        actor=actor_from_user(current_user),
        commit=False,
    )
    crud.events_crud.delete(db, event)


# ---------------------------------------------------------------------------
# Recurrence
# ---------------------------------------------------------------------------


@router.patch("/{event_id}/recurrence", response_model=EventPublic)
def set_recurrence(
    event_id: uuid.UUID,
    payload: RecurrenceUpdate,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    """Set/replace/clear the RRULE on a series master.

    Sending ``{"recurrence": null}`` clears the rule (the event becomes a
    one-off). Sending a ``RecurrenceRule`` sets/replaces it. EXDATEs are
    cleared when the rule changes to avoid stale skips.
    """
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if event.recurrence_master_id is not None:
        raise HTTPException(
            status_code=400,
            detail="Cannot set a recurrence rule on a detached occurrence",
        )

    new_rrule = format_rrule(payload.recurrence) if payload.recurrence else None
    old_rrule = event.rrule

    if event.venue_id is not None:
        _check_recurrence_conflicts(
            db,
            venue_id=event.venue_id,
            start_time=event.start_time,
            end_time=event.end_time,
            rrule_str=new_rrule,
            exdates=None,
            exclude_event_id=event.id,
            timezone=event.timezone,
        )

    event.rrule = new_rrule
    event.recurrence_exdates = []
    db.add(event)
    db.commit()
    db.refresh(event)

    # Series schedule changed → re-broadcast the master REQUEST so each
    # attendee's calendar refreshes. Per-occurrence RSVPers' instance
    # entries stay intact (master UID + their RECURRENCE-ID); the master
    # SEQUENCE bump is what nudges Google/Apple/Outlook to re-render the
    # series.
    if old_rrule != new_rrule:
        run_async(_bump_and_dispatch_itip_update, db, event)
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.RECURRENCE_SET,
        actor=actor_from_user(current_user),
        changes={"rrule": {"old": old_rrule, "new": new_rrule}}
        if old_rrule != new_rrule
        else None,
    )
    return _to_public(event)


@router.get("/{event_id}/overrides", response_model=list[EventPublic])
def list_overrides(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> list[EventPublic]:
    """Detached override children of a recurring series master.

    Returns rows that point at ``event_id`` via ``recurrence_master_id``.
    Surfaces instances that were edited/moved in isolation so users can
    discover them in the UI without hitting opaque "Venue already booked"
    conflicts on overlapping master schedules.
    """
    master = crud.events_crud.get(db, event_id)
    if not master:
        raise HTTPException(status_code=404, detail="Event not found")
    children, _total = crud.events_crud.find(
        db,
        recurrence_master_id=event_id,
        sort_by="start_time",
        sort_order="asc",
        limit=500,
    )
    venue_map = _venue_map_for_events(db, children)
    track_map = _track_map_for_events(db, children)
    return [_to_public(c, venue_map, track_map) for c in children]


@router.post("/{event_id}/detach-occurrence", response_model=EventPublic)
def detach_occurrence(
    event_id: uuid.UUID,
    payload: OccurrenceRef,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    """Materialize a single occurrence of a recurring series as its own row.

    Adds ``occurrence_start`` to the master's ``recurrence_exdates`` so the
    expander stops emitting it, and creates a child event row with
    ``recurrence_master_id = event_id`` copying fields from the master but
    with its ``start_time``/``end_time`` set to the chosen occurrence window.
    The child has NO ``rrule`` — it's a standalone override.
    """
    from app.api.event.models import Events

    master = crud.events_crud.get(db, event_id)
    if not master:
        raise HTTPException(status_code=404, detail="Event not found")
    if not master.rrule:
        raise HTTPException(
            status_code=400,
            detail="Event is not a recurring series",
        )

    duration = master.end_time - master.start_time
    occ_start = payload.occurrence_start
    occ_end = occ_start + duration

    # Idempotency: if this occurrence was already detached (e.g. a network
    # retry or a stale-cache re-trigger of "Edit only this event"), return the
    # existing override instead of creating a second standalone row. Skips the
    # exdate append and iTIP re-send so retries neither duplicate the event nor
    # double-send calendar invites.
    existing_child = crud.events_crud.get_detached_child(db, master.id, occ_start)
    if existing_child is not None:
        return _to_public(existing_child)

    exdate_iso = occ_start.isoformat()
    existing = list(master.recurrence_exdates or [])
    if exdate_iso not in existing:
        existing.append(exdate_iso)
    master.recurrence_exdates = existing

    child = Events(
        tenant_id=master.tenant_id,
        popup_id=master.popup_id,
        owner_id=master.owner_id,
        title=master.title,
        content=master.content,
        start_time=occ_start,
        end_time=occ_end,
        timezone=master.timezone,
        cover_url=master.cover_url,
        meeting_url=master.meeting_url,
        max_participant=master.max_participant,
        tags=list(master.tags or []),
        venue_id=master.venue_id,
        custom_location_name=master.custom_location_name,
        custom_location_url=master.custom_location_url,
        track_id=master.track_id,
        visibility=master.visibility,
        require_approval=master.require_approval,
        kind=master.kind,
        host_id=master.host_id,
        host_display_name=master.host_display_name,
        collaborator_ids=list(master.collaborator_ids or []),
        highlighted=master.highlighted,
        attendance_mode=master.attendance_mode,
        status=master.status,
        rrule=None,
        recurrence_master_id=master.id,
        recurrence_exdates=[],
    )
    db.add(master)
    db.add(child)
    db.commit()
    db.refresh(child)

    # The detached instance has its own row now → tell anyone who RSVPd
    # to that occurrence to drop the master+RECURRENCE-ID entry, then
    # send a fresh REQUEST under the child's UID so the entry re-imports
    # against the override row. Best-effort; SMTP failures don't roll back
    # the detach.
    try:
        run_async(
            _bump_and_dispatch_itip_cancel, db, master, occurrence_start=occ_start
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "iTIP CANCEL on detach for {} occ={} failed: {}",
            master.id,
            occ_start,
            exc,
        )
    try:
        master_recipients = _gather_event_recipients(
            db, master, occurrence_start=occ_start
        )
        # Re-target recipients at the new child row; UID will be
        # ``{child.id}@edgeos`` because we strip per-recipient
        # ``occurrence_start`` (the child is standalone, no RECURRENCE-ID).
        child_recipients = [{**r, "occurrence_start": None} for r in master_recipients]
        if child_recipients and not is_event_over(child):
            run_async(_send_event_itip, db, child, child_recipients, method="REQUEST")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "iTIP REQUEST for detached child {} failed: {}",
            child.id,
            exc,
        )

    # Re-point the occurrence's RSVPs onto the standalone child so the detached
    # event owns its attendee list instead of leaving them orphaned on the
    # master (keyed by occurrence_start). Done AFTER the iTIP dispatch above,
    # which gathers recipients from the master occurrence — moving the rows
    # first would leave those emails with no recipients.
    from app.api.event_participant.crud import event_participants_crud

    event_participants_crud.repoint_occurrence_to_event(
        db, master.id, occ_start, child.id
    )
    # Attendance history follows the rows it describes.
    from app.api.event_participant.check_in_crud import event_check_ins_crud

    event_check_ins_crud.repoint_occurrence_to_event(db, master.id, occ_start, child.id)
    db.commit()
    db.refresh(child)

    detach_snapshot = build_event_snapshot(db, master)
    detach_snapshot["occurrence_start"] = occ_start.isoformat()
    detach_snapshot["detached_child_id"] = str(child.id)
    record_event_audit(
        db,
        event=master,
        action=EventAuditAction.OCCURRENCE_DETACHED,
        actor=actor_from_user(current_user),
        snapshot=detach_snapshot,
    )
    return _to_public(child)


@router.delete("/{event_id}/occurrence", status_code=status.HTTP_204_NO_CONTENT)
def delete_occurrence(
    event_id: uuid.UUID,
    payload: OccurrenceRef,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> None:
    """Skip a single occurrence by appending it to the master's EXDATEs.

    Does NOT delete the master series. If you want to delete the whole
    series, call DELETE /events/{id}.
    """
    master = crud.events_crud.get(db, event_id)
    if not master:
        raise HTTPException(status_code=404, detail="Event not found")
    if not master.rrule:
        raise HTTPException(
            status_code=400,
            detail="Event is not a recurring series",
        )
    exdate_iso = payload.occurrence_start.isoformat()
    existing = list(master.recurrence_exdates or [])
    if exdate_iso not in existing:
        existing.append(exdate_iso)
    master.recurrence_exdates = existing
    db.add(master)
    db.commit()
    # Tell anyone RSVPd to this single instance to drop it; the rest of
    # the series is unaffected because the per-recipient ICS carries the
    # matching RECURRENCE-ID.
    try:
        run_async(
            _bump_and_dispatch_itip_cancel,
            db,
            master,
            occurrence_start=payload.occurrence_start,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "iTIP CANCEL on skip for {} occ={} failed: {}",
            master.id,
            payload.occurrence_start,
            exc,
        )
    skip_snapshot = build_event_snapshot(db, master)
    skip_snapshot["occurrence_start"] = payload.occurrence_start.isoformat()
    record_event_audit(
        db,
        event=master,
        action=EventAuditAction.OCCURRENCE_SKIPPED,
        actor=actor_from_user(current_user),
        snapshot=skip_snapshot,
    )


# ---------------------------------------------------------------------------
# Availability check
# ---------------------------------------------------------------------------


def _run_availability_check(
    db: Session,
    payload: EventAvailabilityCheck,
    *,
    allow_unbookable: bool = False,
) -> EventAvailabilityResult:
    """Shared implementation for the user- and portal-facing availability checks.

    ``allow_unbookable`` lets backoffice (admin) callers continue past the
    UNBOOKABLE check — it's a portal-facing restriction only. The remaining
    conflict scan still runs so admins still see overlapping bookings.
    """
    from app.api.event_venue.models import EventVenues

    venue = db.get(EventVenues, payload.venue_id)
    if not venue:
        raise HTTPException(status_code=404, detail="Venue not found")
    effective_mode = _resolve_effective_booking_mode(
        db, venue, payload.start_time, payload.end_time
    )
    if not allow_unbookable and effective_mode == VenueBookingMode.UNBOOKABLE:
        return EventAvailabilityResult(
            available=False,
            conflicts=[],
            reason="Venue is not bookable at the selected time",
            effective_booking_mode=effective_mode,
        )

    window_start, window_end = crud.compute_booking_window(
        payload.start_time,
        payload.end_time,
        venue.setup_time_minutes,
        venue.teardown_time_minutes,
    )
    conflicts = crud.events_crud.find_venue_conflicts(
        db,
        venue_id=payload.venue_id,
        window_start=window_start,
        window_end=window_end,
        exclude_event_id=payload.exclude_event_id,
    )
    return EventAvailabilityResult(
        available=len(conflicts) == 0,
        conflicts=[c.id for c in conflicts],
        reason=None if not conflicts else "Conflicts with existing events",
        effective_booking_mode=effective_mode,
    )


@router.post("/check-availability", response_model=EventAvailabilityResult)
def check_availability(
    payload: EventAvailabilityCheck,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> EventAvailabilityResult:
    """Check whether a venue is free for a candidate time window."""
    return _run_availability_check(db, payload, allow_unbookable=True)


@router.post(
    "/portal/events/check-availability",
    response_model=EventAvailabilityResult,
    tags=["events"],
)
def check_availability_portal(
    payload: EventAvailabilityCheck,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventAvailabilityResult:
    """Portal-facing variant of /check-availability authenticated as a human.

    For PRIVATE events that the viewer cannot fully see, the conflict is
    returned as an opaque entry in ``opaque_conflicts`` (EventOpaque) instead
    of a raw UUID in ``conflicts``. This lets the portal render a "Busy" block
    without leaking the event's metadata.
    """
    from sqlmodel import select as _select

    from app.api.event.models import EventInvitations as _EventInvitations
    from app.api.event_venue.models import EventVenues as _EventVenues
    from app.api.group.crud import groups_crud
    from app.services.event_visibility import project_event_for

    # Base availability check (open hours, booking mode gate).
    venue = db.get(_EventVenues, payload.venue_id)
    if not venue:
        raise HTTPException(status_code=404, detail="Venue not found")
    # Popup-scoped API keys may only probe venues of their own popup.
    ensure_api_key_popup(token_payload, venue.popup_id)
    effective_mode = _resolve_effective_booking_mode(
        db, venue, payload.start_time, payload.end_time
    )
    if effective_mode == VenueBookingMode.UNBOOKABLE:
        return EventAvailabilityResult(
            available=False,
            conflicts=[],
            reason="Venue is not bookable at the selected time",
            effective_booking_mode=effective_mode,
        )

    window_start, window_end = crud.compute_booking_window(
        payload.start_time,
        payload.end_time,
        venue.setup_time_minutes,
        venue.teardown_time_minutes,
    )
    conflict_events = crud.events_crud.find_venue_conflicts(
        db,
        venue_id=payload.venue_id,
        window_start=window_start,
        window_end=window_end,
        exclude_event_id=payload.exclude_event_id,
    )

    if not conflict_events:
        return EventAvailabilityResult(
            available=True,
            effective_booking_mode=effective_mode,
        )

    # Pre-compute viewer's group membership once for this popup.
    # Use the venue's popup_id as the scope for group lookup.
    viewer_group_ids = groups_crud.get_human_group_ids(
        db, current_human.id, venue.popup_id
    )

    from app.api.popup.guards import get_popup_or_404
    from app.api.popup.status import is_popup_unpublished
    from app.services.calendar_access import open_calendar_ids

    popup = get_popup_or_404(db, venue.popup_id)
    popup_unpublished = is_popup_unpublished(popup)
    calendar_closed = not open_calendar_ids(db, [popup], current_human.id)

    # Build invitee sets for invitation-based PRIVATE events (group_id IS NULL),
    # or for every event when only an invitation can open one.
    private_invitation_event_ids = [
        ev.id
        for ev in conflict_events
        if calendar_closed
        or (ev.visibility == EventVisibility.PRIVATE and ev.group_id is None)
    ]
    invited_map: dict[uuid.UUID, set[uuid.UUID]] = {}
    if private_invitation_event_ids:
        invs = list(
            db.exec(
                _select(_EventInvitations).where(
                    _EventInvitations.event_id.in_(private_invitation_event_ids),
                    _EventInvitations.human_id == current_human.id,
                )
            ).all()
        )
        for inv in invs:
            invited_map.setdefault(inv.event_id, set()).add(inv.human_id)

    class _Viewer:
        id = current_human.id

    viewer = _Viewer()

    full_conflict_ids: list[uuid.UUID] = []
    opaque_conflicts: list = []

    for ev in conflict_events:
        result = project_event_for(
            viewer=viewer,
            event=ev,
            viewer_group_ids=viewer_group_ids,
            is_admin_in_popup=False,
            mode="availability",
            invitee_ids=invited_map.get(ev.id, set()),
            popup_unpublished=popup_unpublished,
            calendar_closed=calendar_closed,
        )
        if result is None:
            # listing-mode None: should not happen in availability mode, but guard
            continue
        from app.api.event.schemas import EventOpaque as _EventOpaque

        if isinstance(result, _EventOpaque):
            opaque_conflicts.append(result)
        else:
            full_conflict_ids.append(ev.id)

    return EventAvailabilityResult(
        available=len(full_conflict_ids) == 0 and len(opaque_conflicts) == 0,
        conflicts=full_conflict_ids,
        reason=(
            None
            if not full_conflict_ids and not opaque_conflicts
            else "Conflicts with existing events"
        ),
        effective_booking_mode=effective_mode,
        opaque_conflicts=opaque_conflicts,
    )


# Cap on how many conflicting occurrences we report up-front to the
# frontend. Most series are short and this is enough to surface the first
# few problems without unbounded payloads on pathological inputs.
_MAX_REPORTED_OCCURRENCE_CONFLICTS = 20


def _conflicting_event_summary(
    db,
    venue_id: uuid.UUID,
    start_time: datetime,
    end_time: datetime,
    exclude_event_id: uuid.UUID | None = None,
) -> tuple[list[uuid.UUID], list[str]]:
    """Return the ids + first three titles of events colliding with the
    given window on ``venue_id``. Used to populate ``OccurrenceConflict``
    without re-running the full open-hours / booking-mode gates."""
    from app.api.event_venue.models import EventVenues

    venue = db.get(EventVenues, venue_id)
    if not venue:
        return [], []
    window_start, window_end = crud.compute_booking_window(
        start_time,
        end_time,
        venue.setup_time_minutes,
        venue.teardown_time_minutes,
    )
    conflicts = crud.events_crud.find_venue_conflicts(
        db,
        venue_id=venue_id,
        window_start=window_start,
        window_end=window_end,
        exclude_event_id=exclude_event_id,
    )
    return [c.id for c in conflicts], [c.title for c in conflicts[:3]]


@router.post(
    "/check-recurring-availability",
    response_model=EventRecurringAvailabilityResult,
)
def check_recurring_availability(
    payload: EventRecurringAvailabilityCheck,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> EventRecurringAvailabilityResult:
    """Server-side preflight for a (possibly recurring) event.

    Mirrors what ``POST /events`` runs via ``_check_recurrence_conflicts``,
    but returns a structured per-occurrence list instead of raising on the
    first clash — so the form indicator can show every conflict up front
    instead of revealing them one 409 at a time.

    Non-recurring inputs fall back to the single-window check and project
    the result into the same ``OccurrenceConflict`` shape so the frontend
    only has one branch to handle.
    """
    from app.api.event_venue.models import EventVenues

    # No venue → nothing to check. Treat as available so the indicator
    # doesn't fire on online-only / custom-location events.
    if payload.venue_id is None:
        return EventRecurringAvailabilityResult(
            available=True, total_occurrences=0, checked_occurrences=0
        )

    venue = db.get(EventVenues, payload.venue_id)
    if not venue:
        raise HTTPException(status_code=404, detail="Venue not found")

    # Compose the rrule string up front so a malformed rule fails fast
    # with the same 400 the create path would raise.
    rrule_str = format_rrule(payload.recurrence) if payload.recurrence else None

    duration = payload.end_time - payload.start_time

    # Non-recurring fast-path: reuse the single-window result and project
    # it into the recurring result schema.
    if not rrule_str:
        single = _run_availability_check(
            db,
            EventAvailabilityCheck(
                venue_id=payload.venue_id,
                start_time=payload.start_time,
                end_time=payload.end_time,
                exclude_event_id=payload.exclude_event_id,
            ),
            allow_unbookable=True,
        )
        if single.available:
            return EventRecurringAvailabilityResult(
                available=True,
                total_occurrences=1,
                checked_occurrences=1,
            )
        _ids, titles = _conflicting_event_summary(
            db,
            venue_id=payload.venue_id,
            start_time=payload.start_time,
            end_time=payload.end_time,
            exclude_event_id=payload.exclude_event_id,
        )
        return EventRecurringAvailabilityResult(
            available=False,
            total_occurrences=1,
            checked_occurrences=1,
            conflicts=[
                OccurrenceConflict(
                    occurrence_start=payload.start_time,
                    local_label=_format_occurrence_label(
                        payload.start_time, payload.timezone
                    ),
                    reason=single.reason or "Slot unavailable",
                    conflicting_event_ids=single.conflicts,
                    conflicting_titles=titles,
                    effective_booking_mode=single.effective_booking_mode,
                )
            ],
        )

    try:
        rule = parse_rrule(rrule_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid RRULE: {exc}")
    if rule is None:
        # Defensive — format_rrule -> parse_rrule should always round-trip.
        return EventRecurringAvailabilityResult(
            available=True, total_occurrences=0, checked_occurrences=0
        )

    occurrences = expand(
        dtstart=payload.start_time,
        rule=rule,
        exdates=list(payload.exdates or []),
        max_occurrences=DEFAULT_MAX_OCCURRENCES,
        timezone=payload.timezone,
    )
    total = len(occurrences)
    conflicts: list[OccurrenceConflict] = []
    truncated = False
    checked = 0

    for occ_start in occurrences:
        checked += 1
        issue = _find_venue_availability_issue(
            db,
            venue_id=payload.venue_id,
            start_time=occ_start,
            end_time=occ_start + duration,
            exclude_event_id=payload.exclude_event_id,
            allow_unbookable=True,
        )
        if issue is None:
            continue
        code, detail = issue
        # For 409 booking clashes also surface the conflicting titles/ids
        # so the indicator can name the offending event without an extra
        # round-trip.
        ids: list[uuid.UUID] = []
        titles: list[str] = []
        if code == 409 and detail.startswith("Venue already booked ("):
            ids, titles = _conflicting_event_summary(
                db,
                venue_id=payload.venue_id,
                start_time=occ_start,
                end_time=occ_start + duration,
                exclude_event_id=payload.exclude_event_id,
            )
        conflicts.append(
            OccurrenceConflict(
                occurrence_start=occ_start,
                local_label=_format_occurrence_label(occ_start, payload.timezone),
                reason=detail,
                conflicting_event_ids=ids,
                conflicting_titles=titles,
            )
        )
        if len(conflicts) >= _MAX_REPORTED_OCCURRENCE_CONFLICTS:
            truncated = True
            break

    return EventRecurringAvailabilityResult(
        available=len(conflicts) == 0,
        total_occurrences=total,
        checked_occurrences=checked,
        conflicts=conflicts,
        truncated=truncated,
    )


# ---------------------------------------------------------------------------
# Invitations (bulk paste)
# ---------------------------------------------------------------------------


@router.get("/{event_id}/invitations", response_model=list[EventInvitationPublic])
def list_invitations(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> list[EventInvitationPublic]:
    from sqlmodel import select

    from app.api.event.models import EventInvitations
    from app.api.human.models import Humans

    rows = db.exec(
        select(EventInvitations, Humans)
        .where(EventInvitations.event_id == event_id)
        .where(Humans.id == EventInvitations.human_id)
    ).all()
    return [
        EventInvitationPublic(
            id=inv.id,
            event_id=inv.event_id,
            human_id=inv.human_id,
            email=human.email,
            first_name=human.first_name,
            last_name=human.last_name,
            created_at=inv.created_at,
        )
        for inv, human in rows
    ]


def _run_bulk_invite(
    db,
    event,
    emails: Iterable[str],
    inviter_id: uuid.UUID,
) -> EventInvitationBulkResult:
    """Create invitations for the given emails (skipping unknowns and dupes).

    Shared by the staff-side and portal bulk-invite endpoints. Caller is
    responsible for resolving the event and authorising the inviter.
    """
    from sqlmodel import select

    from app.api.human.models import Humans

    cleaned = {e.strip().lower() for e in emails if e.strip()}
    if not cleaned:
        raise HTTPException(status_code=400, detail="No valid emails provided")

    humans = list(
        db.exec(
            select(Humans)
            .where(Humans.tenant_id == event.tenant_id)
            .where(email_in(Humans.email, cleaned))
        ).all()
    )
    found_by_email = {h.email.lower(): h for h in humans}
    not_found = sorted(e for e in cleaned if e not in found_by_email)

    created, skipped_ids = crud.invitations_crud.create_bulk_for_humans(
        db,
        event=event,
        humans=list(found_by_email.values()),
        inviter_id=inviter_id,
    )
    id_to_email = {h.id: email for email, h in found_by_email.items()}
    skipped_existing = sorted(id_to_email[hid] for hid in skipped_ids)

    by_id = {h.id: h for h in found_by_email.values()}
    invited_public = [
        EventInvitationPublic(
            id=inv.id,
            event_id=inv.event_id,
            human_id=inv.human_id,
            email=by_id[inv.human_id].email,
            first_name=by_id[inv.human_id].first_name,
            last_name=by_id[inv.human_id].last_name,
            created_at=inv.created_at,
        )
        for inv in created
    ]

    return EventInvitationBulkResult(
        invited=invited_public,
        skipped_existing=skipped_existing,
        not_found=not_found,
    )


@router.post(
    "/{event_id}/invitations",
    response_model=EventInvitationBulkResult,
    status_code=status.HTTP_201_CREATED,
)
def bulk_invite(
    event_id: uuid.UUID,
    payload: EventInvitationBulkCreate,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventInvitationBulkResult:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    # Groups-rework: mutual exclusion (T-gr-036). Group-scoped PRIVATE events
    # use group membership as the access control list; explicit invitations
    # are not allowed alongside a group_id.
    if event.group_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This event is scoped to a group. Explicit invitations are not "
                "allowed on group-scoped PRIVATE events."
            ),
        )
    result = _run_bulk_invite(db, event, payload.emails, current_user.id)
    run_async(_send_event_invitation_emails, db, event, result.invited)
    invite_snapshot = build_event_snapshot(db, event)
    invite_snapshot["invited_emails"] = list(payload.emails)
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.INVITATION_ADDED,
        actor=actor_from_user(current_user),
        snapshot=invite_snapshot,
    )
    return result


@router.delete(
    "/{event_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_invitation(
    event_id: uuid.UUID,
    invitation_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> None:
    inv = crud.invitations_crud.get(db, invitation_id)
    if not inv or inv.event_id != event_id:
        raise HTTPException(status_code=404, detail="Invitation not found")
    removed_human_id = getattr(inv, "human_id", None)
    crud.invitations_crud.delete(db, inv)
    event = crud.events_crud.get(db, event_id)
    if event is not None:
        inv_snapshot = build_event_snapshot(db, event)
        inv_snapshot["removed_invitation_id"] = str(invitation_id)
        if removed_human_id is not None:
            inv_snapshot["removed_human_id"] = str(removed_human_id)
        record_event_audit(
            db,
            event=event,
            action=EventAuditAction.INVITATION_REMOVED,
            actor=actor_from_user(current_user),
            snapshot=inv_snapshot,
        )


# ---------------------------------------------------------------------------
# Portal invitations — event owner or host
# ---------------------------------------------------------------------------


def _event_collaborator_ids(event) -> list[uuid.UUID]:
    """Collaborator ids on an event as real UUIDs.

    The column is a native ``uuid[]`` so values normally arrive as UUIDs, but
    we coerce defensively (expanded occurrence pseudo-rows / JSON round-trips
    can surface strings) and drop anything unparseable.
    """
    out: list[uuid.UUID] = []
    for value in getattr(event, "collaborator_ids", None) or []:
        if isinstance(value, uuid.UUID):
            out.append(value)
            continue
        try:
            out.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return out


def _human_id_manages_event(event, human_id: uuid.UUID) -> bool:
    """Whether the human id may manage an event (edit / cancel / invitations).

    True for the event's owner (creator), its designated host, or any of its
    collaborators — all carry the same responsibility over the event even
    though they didn't create it. ``host_id`` is NULL when no directory human
    was assigned; ``collaborator_ids`` is empty when none were added.
    """
    from app.services.event_visibility import human_manages_event

    return human_manages_event(event, human_id)


def _human_manages_event(event, current_human) -> bool:
    """``_human_id_manages_event`` for an authenticated human object."""
    return _human_id_manages_event(event, current_human.id)


def _resolve_collaborators(
    db, event, *, include_email: bool = False
) -> list[EventCollaboratorPublic]:
    """Resolve an event's ``collaborator_ids`` to slim human profiles.

    Preserves the stored order and silently skips ids that no longer resolve
    to a human in the tenant. Returns ``[]`` when there are no collaborators.

    ``include_email`` adds the human's email to each profile so a nameless
    collaborator chip can fall back to it. Only the admin (backoffice)
    endpoints set this; the portal leaves it off so organizer emails aren't
    exposed to every viewer of a public event.
    """
    ids = _event_collaborator_ids(event)
    if not ids:
        return []

    from sqlmodel import select

    from app.api.human.models import Humans

    rows = db.exec(select(Humans).where(Humans.id.in_(ids))).all()
    by_id = {h.id: h for h in rows}
    resolved: list[EventCollaboratorPublic] = []
    for cid in ids:
        human = by_id.get(cid)
        if human is None:
            continue
        resolved.append(
            EventCollaboratorPublic(
                id=human.id,
                first_name=human.first_name,
                last_name=human.last_name,
                picture_url=human.picture_url,
                email=human.email if include_email else None,
            )
        )
    return resolved


def _with_collaborators(
    db, public: EventPublic, event, *, include_email: bool = False
) -> EventPublic:
    """Attach resolved collaborator profiles to a single-event response."""
    return public.model_copy(
        update={
            "collaborators": _resolve_collaborators(
                db, event, include_email=include_email
            )
        }
    )


def _ensure_portal_event_owner(db, event_id: uuid.UUID, current_human):
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if not _human_manages_event(event, current_human):
        raise HTTPException(
            status_code=403,
            detail="Only the event owner or host can manage invitations",
        )
    return event


@router.get(
    "/portal/events/{event_id}/invitations",
    response_model=list[EventInvitationPublic],
)
def list_portal_invitations(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> list[EventInvitationPublic]:
    from sqlmodel import select

    from app.api.event.models import EventInvitations
    from app.api.human.models import Humans

    event = _ensure_portal_event_owner(db, event_id, current_human)
    ensure_api_key_popup(token_payload, event.popup_id)
    rows = db.exec(
        select(EventInvitations, Humans)
        .where(EventInvitations.event_id == event_id)
        .where(Humans.id == EventInvitations.human_id)
    ).all()
    return [
        EventInvitationPublic(
            id=inv.id,
            event_id=inv.event_id,
            human_id=inv.human_id,
            email=human.email,
            first_name=human.first_name,
            last_name=human.last_name,
            created_at=inv.created_at,
        )
        for inv, human in rows
    ]


class EventApprovalPayload(BaseModel):
    reason: str | None = None


async def _send_event_approval_email(
    db,
    event,
    *,
    approved: bool,
    reason: str | None,
) -> None:
    """Best-effort email to the event creator after an approval decision."""
    from app.api.human.models import Humans
    from app.core.config import settings
    from app.services.email import (
        EventApprovalApprovedContext,
        EventApprovalRejectedContext,
        get_email_service,
    )

    if not settings.emails_enabled:
        return

    human = db.get(Humans, event.owner_id)
    if not human or not human.email:
        return

    popup = getattr(event, "popup", None)
    popup_name = popup.name if popup else ""
    popup_slug = getattr(popup, "slug", None) if popup else None
    venue_title = getattr(getattr(event, "venue", None), "title", "") or ""

    event_url = ""
    if popup_slug and popup and popup.tenant:
        from app.api.tenant.utils import get_portal_url

        portal_base = get_portal_url(popup.tenant)
        event_url = f"{portal_base.rstrip('/')}/portal/{popup_slug}/events/{event.id}"

    when = (
        format_event_when(event.start_time, event.timezone) if event.start_time else ""
    )

    service = get_email_service()
    from_address = popup.tenant.sender_email if popup and popup.tenant else None
    from_name = popup.tenant.sender_name if popup and popup.tenant else None

    try:
        if approved:
            await service.send_event_approval_approved(
                to=human.email,
                subject=f'Your event "{event.title}" was approved',
                context=EventApprovalApprovedContext(
                    first_name=human.first_name or "",
                    event_title=event.title or "",
                    popup_name=popup_name,
                    event_when=when,
                    venue_title=venue_title,
                    event_url=event_url,
                    reason=reason or "",
                ),
                from_address=from_address,
                from_name=from_name,
                popup_id=event.popup_id,
                db_session=db,
            )
        else:
            await service.send_event_approval_rejected(
                to=human.email,
                subject=f'Your event "{event.title}" was not approved',
                context=EventApprovalRejectedContext(
                    first_name=human.first_name or "",
                    event_title=event.title or "",
                    popup_name=popup_name,
                    event_when=when,
                    venue_title=venue_title,
                    reason=reason or "",
                ),
                from_address=from_address,
                from_name=from_name,
                popup_id=event.popup_id,
                db_session=db,
            )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Failed to send event approval email for {}: {}", event.id, exc)


@router.post("/{event_id}/approve", response_model=EventPublic)
def approve_event(
    event_id: uuid.UUID,
    payload: EventApprovalPayload,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status != EventStatus.PENDING_APPROVAL:
        raise HTTPException(
            status_code=400,
            detail=f"Event is not pending approval (status={event.status})",
        )
    event.status = EventStatus.PUBLISHED
    # Preserve the visibility the creator chose at submission — approval only
    # flips the status to published. Pending events are kept out of the public
    # feed by the status gate in ``_portal_visibility_filter``, not by
    # overwriting their visibility here.
    db.add(event)
    db.commit()
    db.refresh(event)
    run_async(
        _send_event_approval_email, db, event, approved=True, reason=payload.reason
    )

    # Now that the event is live, push the calendar invite to anyone who
    # had been invited or RSVPd while it was pending. Both paths go to
    # ``send_event_itip`` so the per-recipient occurrence_start (for any
    # recurring-instance RSVPers) and stable master UID land correctly.
    try:
        recipients = _gather_event_recipients(db, event)
        if recipients:
            run_async(_send_event_itip, db, event, recipients, method="REQUEST")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "Failed to dispatch iTIP REQUEST on approve for {}: {}",
            event.id,
            exc,
        )

    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.APPROVED,
        actor=actor_from_user(current_user),
    )

    return _to_public(event)


@router.post("/{event_id}/reject", response_model=EventPublic)
def reject_event(
    event_id: uuid.UUID,
    payload: EventApprovalPayload,
    db: AdminOrApiKeySession_EventsWrite,
    current_user: AdminOrApiKey_EventsWrite,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.status != EventStatus.PENDING_APPROVAL:
        raise HTTPException(
            status_code=400,
            detail=f"Event is not pending approval (status={event.status})",
        )
    event.status = EventStatus.REJECTED
    event.rejection_reason = payload.reason
    db.add(event)
    db.commit()
    db.refresh(event)
    run_async(
        _send_event_approval_email, db, event, approved=False, reason=payload.reason
    )
    reject_snapshot = build_event_snapshot(db, event)
    reject_snapshot["rejection_reason"] = payload.reason
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.REJECTED,
        actor=actor_from_user(current_user),
        snapshot=reject_snapshot,
    )
    return _to_public(event)


@router.post(
    "/portal/events/{event_id}/invitations",
    response_model=EventInvitationBulkResult,
    status_code=status.HTTP_201_CREATED,
)
def bulk_invite_portal(
    event_id: uuid.UUID,
    payload: EventInvitationBulkCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventInvitationBulkResult:
    event = _ensure_portal_event_owner(db, event_id, current_human)
    ensure_api_key_popup(token_payload, event.popup_id)
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    # Groups-rework: mutual exclusion (T-gr-036). Group-scoped PRIVATE events
    # use group membership; explicit invitations are not allowed.
    if event.group_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "This event is scoped to a group. Explicit invitations are not "
                "allowed on group-scoped PRIVATE events."
            ),
        )
    result = _run_bulk_invite(db, event, payload.emails, current_human.id)
    run_async(_send_event_invitation_emails, db, event, result.invited)
    invite_snapshot = build_event_snapshot(db, event)
    invite_snapshot["invited_emails"] = list(payload.emails)
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.INVITATION_ADDED,
        actor=actor_from_human(current_human),
        snapshot=invite_snapshot,
    )
    return result


@router.delete(
    "/portal/events/{event_id}/invitations/{invitation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_portal_invitation(
    event_id: uuid.UUID,
    invitation_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> None:
    event = _ensure_portal_event_owner(db, event_id, current_human)
    ensure_api_key_popup(token_payload, event.popup_id)
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    inv = crud.invitations_crud.get(db, invitation_id)
    if not inv or inv.event_id != event_id:
        raise HTTPException(status_code=404, detail="Invitation not found")
    removed_human_id = getattr(inv, "human_id", None)
    crud.invitations_crud.delete(db, inv)
    inv_snapshot = build_event_snapshot(db, event)
    inv_snapshot["removed_invitation_id"] = str(invitation_id)
    if removed_human_id is not None:
        inv_snapshot["removed_human_id"] = str(removed_human_id)
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.INVITATION_REMOVED,
        actor=actor_from_human(current_human),
        snapshot=inv_snapshot,
    )


# ---------------------------------------------------------------------------
# iCal export
# ---------------------------------------------------------------------------


@router.get(
    "/{event_id}/ics",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Event iCalendar file",
            "content": {"text/calendar": {"schema": {"type": "string"}}},
        }
    },
)
def export_event_ics(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> Response:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    body = _render_ics(event)
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="event-{event.id}.ics"'},
    )


# ---------------------------------------------------------------------------
# Portal endpoints (human token)
# ---------------------------------------------------------------------------


def _portal_visibility_filter(
    db,
    events: list,
    human_id: uuid.UUID,
    popup_id: uuid.UUID | None = None,
) -> list:
    """Apply visibility rules to a portal event list.

    Rules:
    - unpublished popup (draft / archived): only managers see its events.
    - calendar not open to the human (``calendar_access``): only managers and
      humans invited to the event by name see it.
    - non-published (draft / pending_approval): only managers (owner / host /
      collaborators) see them in listings, whatever their stored visibility.
      This keeps a pending event out of the public feed while preserving the
      visibility the creator chose (restored once approved + published).
    - public: visible to all.
    - private (group-scoped, group_id IS NOT NULL): visible to managers
      (owner / host / collaborators) + group members.
    - private (invitation-based, group_id IS NULL): visible to managers
      (owner / host / collaborators) + invited humans.
    - unlisted: hidden from public listings, but managers (owner / host /
      collaborators) still see their own unlisted events (e.g.
      pending_approval requests they created). Detail is reachable via direct
      link for non-managers.

    The opacity chokepoint (project_event_for with mode='listing') gates the
    group-member / invitee access for PRIVATE events; managers are granted
    access independently via _human_id_manages_event so collaborator/host
    visibility is preserved.
    """
    from sqlmodel import select

    from app.api.event.models import EventInvitations
    from app.api.group.crud import groups_crud
    from app.api.popup.models import Popups
    from app.api.popup.status import is_popup_unpublished
    from app.services.calendar_access import open_calendar_ids
    from app.services.event_visibility import project_event_for

    popup_ids = {e.popup_id for e in events}
    popups = (
        db.exec(select(Popups).where(Popups.id.in_(popup_ids))).all()
        if popup_ids
        else []
    )
    unpublished_popup_ids = {p.id for p in popups if is_popup_unpublished(p)}
    closed_calendar_ids = (
        {p.id for p in popups}
        - unpublished_popup_ids
        - open_calendar_ids(db, popups, human_id)
    )

    # Pre-compute viewer's group membership once per request (one query).
    # If popup_id is not known (legacy callers), fall back to empty set — safe
    # because group membership without popup scope never grants access.
    viewer_group_ids: set[uuid.UUID] = set()
    if popup_id is not None:
        viewer_group_ids = groups_crud.get_human_group_ids(db, human_id, popup_id)

    # Build invitee map for invitation-based PRIVATE events (group_id IS NULL)
    # and for events only an invitation can open (calendar closed to them).
    private_invitation_event_ids = [
        e.id
        for e in events
        if e.popup_id in closed_calendar_ids
        or (e.visibility == EventVisibility.PRIVATE and e.group_id is None)
    ]
    invited_map: dict[uuid.UUID, set[uuid.UUID]] = {}
    if private_invitation_event_ids:
        invs = list(
            db.exec(
                select(EventInvitations).where(
                    EventInvitations.event_id.in_(private_invitation_event_ids),
                    EventInvitations.human_id == human_id,
                )
            ).all()
        )
        for inv in invs:
            invited_map.setdefault(inv.event_id, set()).add(inv.human_id)

    # Fake viewer object with .id for the chokepoint.
    class _Viewer:
        id = human_id

    viewer = _Viewer()

    visible = []
    for e in events:
        manages = _human_id_manages_event(e, human_id)
        if e.popup_id in unpublished_popup_ids:
            if manages:
                visible.append(e)
            continue
        # Draft / pending_approval events are never listed to non-managers,
        # regardless of their stored visibility.
        if e.status != EventStatus.PUBLISHED:
            if manages:
                visible.append(e)
            continue
        if e.popup_id in closed_calendar_ids:
            if manages or human_id in invited_map.get(e.id, set()):
                visible.append(e)
            continue
        if e.visibility == EventVisibility.PUBLIC:
            visible.append(e)
        elif e.visibility == EventVisibility.UNLISTED:
            if manages:
                visible.append(e)
        elif e.visibility == EventVisibility.PRIVATE:
            # Managers (owner / host / collaborators) always see their event.
            # Group members and invited humans are gated by the opacity
            # chokepoint (group-scoped vs invitation-based privacy).
            if manages or (
                project_event_for(
                    viewer=viewer,
                    event=e,
                    viewer_group_ids=viewer_group_ids,
                    is_admin_in_popup=False,
                    mode="listing",
                    invitee_ids=invited_map.get(e.id, set()),
                )
                is not None
            ):
                visible.append(e)
    return visible


def _rsvp_lookup_key(e) -> tuple[uuid.UUID, datetime | None]:
    """Build the ``(event_id, occurrence_start)`` key used to locate the
    human's RSVP row.

    RSVPs for recurring events are per-occurrence, so every recurring row
    — expanded pseudo-rows, detached override children, and the master
    itself — maps to its own occurrence's ``start_time``.  The master's
    ``start_time`` IS the first occurrence's dtstart, so it shares the
    same key as its expanded siblings.
    """
    is_expanded = e.__dict__.get("_occurrence_id") is not None
    if is_expanded:
        return (e.id, e.start_time)
    if getattr(e, "recurrence_master_id", None):
        return (e.recurrence_master_id, e.start_time)
    if getattr(e, "rrule", None):
        return (e.id, e.start_time)
    return (e.id, None)


def _filter_rsvped_events(db, events: list, human_id: uuid.UUID) -> list:
    """Return only the events from ``events`` that ``human_id`` has RSVPed to.

    Queries ``EventParticipants`` in a single batched call and filters
    in-memory, so both ``list_portal_events`` and calendar-summary can
    reuse the same logic without duplicating the DB round-trip.
    """
    from sqlmodel import select

    from app.api.event_participant.models import EventParticipants
    from app.api.event_participant.schemas import ParticipantStatus

    keys: list[tuple[uuid.UUID, datetime | None]] = []
    for e in events:
        k = _rsvp_lookup_key(e)
        if k is not None:
            keys.append(k)
    if not keys:
        return []
    event_ids = list({k[0] for k in keys})
    rows = db.exec(
        select(
            EventParticipants.event_id,
            EventParticipants.occurrence_start,
        )
        .where(EventParticipants.profile_id == human_id)
        .where(EventParticipants.event_id.in_(event_ids))
        .where(EventParticipants.status != ParticipantStatus.CANCELLED)
    ).all()
    active_set = {(row[0], row[1]) for row in rows}
    return [
        e for e in events if (k := _rsvp_lookup_key(e)) is not None and k in active_set
    ]


@router.get("/portal/events", response_model=ListModel[EventPublic])
def list_portal_events(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID | None = None,
    event_status: EventStatus | None = None,
    kind: str | None = None,
    venue_id: uuid.UUID | None = None,
    venue_ids: list[uuid.UUID] | None = Query(default=None),
    track_ids: list[uuid.UUID] | None = Query(default=None),
    tags: list[str] | None = Query(default=None),
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    search: str | None = None,
    rsvped_only: bool = False,
    managed_only: bool = False,
    include_hidden: bool = False,
) -> ListModel[EventPublic]:
    # Popup-scoped API keys never see tenant-wide data: an omitted popup_id
    # is forced to the key's popup, a mismatching one raises 403.
    popup_id = resolve_api_key_popup_filter(token_payload, popup_id)
    if popup_id:
        # The portal list always consumes the full window (it groups by day and
        # sorts globally client-side), so we fetch every matching row in one
        # query (``limit=None``). Paging this endpoint only created boundaries
        # where recurring expansion and tie-ordered rows could duplicate.
        events, total = crud.events_crud.find_by_popup(
            db,
            popup_id=popup_id,
            limit=None,
            event_status=event_status,
            kind=kind,
            venue_id=venue_id,
            venue_ids=venue_ids,
            track_ids=track_ids,
            tags=tags,
            start_after=start_after,
            start_before=start_before,
            search=search,
            # "My events" channel: restrict to events the caller manages
            # (owner / host / collaborator) in SQL, so the query returns the
            # managed set directly instead of post-filtering in Python.
            managed_by_human_id=current_human.id if managed_only else None,
        )
    else:
        events, total = crud.events_crud.find(
            db,
            search=search,
            search_fields=["title"],
        )

    # ``managed_only`` already restricted the query to events the caller
    # manages, which are by definition visible to them — skip the owner/invite
    # visibility filter so a managed private/unlisted event is never dropped.
    if managed_only:
        visible = [e for e in events if _human_id_manages_event(e, current_human.id)]
    else:
        visible = _portal_visibility_filter(
            db, events, current_human.id, popup_id=popup_id
        )
    # Cancelled events are removed from every portal listing — owners who want
    # to see them after the fact can still hit the detail URL directly. The
    # ``event_status`` query param can't express "exclude cancelled" alongside
    # ``None`` (which the "mine" channel uses to include drafts/pending), so we
    # filter here unconditionally.
    visible = [e for e in visible if e.status != EventStatus.CANCELLED]

    if rsvped_only:
        visible = _filter_rsvped_events(db, visible, current_human.id)

    # Hide events the human previously dismissed. We hide the series as a
    # whole: an event is filtered if its own id OR its recurrence_master_id
    # sits in the hidden set.
    from sqlmodel import select

    from app.api.event.models import EventHiddenByHuman

    hidden_ids = set(
        db.exec(
            select(EventHiddenByHuman.event_id).where(
                EventHiddenByHuman.human_id == current_human.id
            )
        ).all()
    )
    if hidden_ids and not include_hidden:
        visible = [
            e
            for e in visible
            if e.id not in hidden_ids
            and (e.recurrence_master_id or e.id) not in hidden_ids
        ]

    venue_map = _venue_map_for_events(db, visible)
    track_map = _track_map_for_events(db, visible)

    # RSVP status of current human per event, so cards can render the right
    # inline button without an extra batch call from the client.
    from app.api.event_participant.models import EventParticipants

    rsvp_status_map: dict[tuple[uuid.UUID, datetime | None], str] = {}
    if visible:
        keys = [_rsvp_lookup_key(e) for e in visible]
        event_ids = list({k[0] for k in keys if k is not None})
        if event_ids:
            rows = db.exec(
                select(
                    EventParticipants.event_id,
                    EventParticipants.occurrence_start,
                    EventParticipants.status,
                )
                .where(EventParticipants.profile_id == current_human.id)
                .where(EventParticipants.event_id.in_(event_ids))
            ).all()
            rsvp_status_map = {(row[0], row[1]): row[2] for row in rows}

    def _publicize(e) -> EventPublic:
        pub = _to_public(e, venue_map, track_map)
        updates: dict = {}
        if hidden_ids and (
            e.id in hidden_ids
            or (e.recurrence_master_id and e.recurrence_master_id in hidden_ids)
        ):
            updates["hidden"] = True
        # RSVP rows are scoped to a specific occurrence for recurring events
        # so the user can be "Going" to one instance without flipping the
        # state of every sibling instance.
        rsvp_key = _rsvp_lookup_key(e)
        if rsvp_key is not None and rsvp_key in rsvp_status_map:
            updates["my_rsvp_status"] = rsvp_status_map[rsvp_key]
        if updates:
            pub = pub.model_copy(update=updates)
        return pub

    results = [_publicize(e) for e in visible]
    return ListModel[EventPublic](
        results=results,
        # The list is returned unpaginated, so ``paging`` is informational only.
        # ``total`` is the expanded occurrence count from find_by_popup; the
        # returned count can be lower after visibility post-filtering.
        paging=Paging(offset=0, limit=len(results), total=total),
    )


def _calendar_fully_visible_or_404(
    db, popup_id: uuid.UUID, human_id: uuid.UUID
) -> bool:
    """404 without any view of the calendar; False when it is only partial.

    Aggregates over the whole popup have nothing to say to someone who can
    only see a few of its events.
    """
    from app.services.calendar_access import CalendarView, calendar_view_or_404

    popup = get_published_popup_or_404(db, popup_id)
    return calendar_view_or_404(db, popup, human_id) == CalendarView.full


@router.get("/portal/popup-tags/{popup_id}", response_model=list[str])
def list_portal_popup_tags(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> list[str]:
    """Distinct event tags for the popup — used by the portal events
    toolbar to populate the tag filter."""
    if not _calendar_fully_visible_or_404(db, popup_id, current_human.id):
        return []
    return crud.events_crud.list_distinct_tags(
        db, popup_id=popup_id, only_published_public=False
    )


@router.get("/portal/events/hidden-count")
def portal_hidden_events_count(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID | None = None,
) -> dict[str, int]:
    """Return how many events the human has hidden (optionally for a popup).

    Used by the portal toolbar to render ``Hidden (n)`` without having to
    fetch the full list twice.
    """
    from sqlalchemy import distinct, func
    from sqlmodel import select

    from app.api.event.models import EventHiddenByHuman, Events

    popup_id = resolve_api_key_popup_filter(token_payload, popup_id)

    # We count by distinct hide targets: each hide row is already unique per
    # (human, event), so a plain count of matching events = number of
    # currently-hidden "series or one-off" events. If ``popup_id`` is given,
    # restrict to hides that point at events in that popup.
    stmt = select(func.count(distinct(EventHiddenByHuman.event_id))).where(
        EventHiddenByHuman.human_id == current_human.id
    )
    if popup_id is not None:
        stmt = stmt.select_from(
            EventHiddenByHuman.__table__.join(
                Events.__table__,
                EventHiddenByHuman.event_id == Events.id,
            )
        ).where(Events.popup_id == popup_id)
    count = db.exec(stmt).one()
    return {"count": int(count or 0)}


@router.get("/portal/events/track-counts", response_model=list[TrackEventCount])
def list_portal_track_event_counts(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID,
) -> list[TrackEventCount]:
    """Distinct published-event count per track for a popup.

    Lets the portal track filter / Tracks section render counts and hide
    empty tracks without fetching the whole event list to count on the
    client (which also capped at the page limit).
    """
    ensure_api_key_popup(token_payload, popup_id)
    if not _calendar_fully_visible_or_404(db, popup_id, current_human.id):
        return []
    counts = crud.events_crud.count_published_events_by_track(db, popup_id=popup_id)
    return [
        TrackEventCount(track_id=track_id, event_count=count)
        for track_id, count in counts.items()
    ]


@router.get("/portal/events/venue-counts", response_model=list[VenueEventCount])
def list_portal_venue_event_counts(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID,
) -> list[VenueEventCount]:
    """Distinct published-event count per venue for a popup.

    Lets the portal venue filter render labels + counts and hide venues with
    no events without fetching the whole event list to count on the client
    (which also capped at the page limit).
    """
    ensure_api_key_popup(token_payload, popup_id)
    if not _calendar_fully_visible_or_404(db, popup_id, current_human.id):
        return []
    rows = crud.events_crud.count_published_events_by_venue(db, popup_id=popup_id)
    return [
        VenueEventCount(venue_id=venue_id, venue_title=venue_title, event_count=count)
        for venue_id, venue_title, count in rows
    ]


@router.get("/portal/events/calendar-summary", response_model=list[DayEventCount])
def portal_calendar_summary(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID,
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    search: str | None = None,
    tags: list[str] | None = Query(default=None),
    track_ids: list[uuid.UUID] | None = Query(default=None),
    venue_ids: list[uuid.UUID] | None = Query(default=None),
    rsvped_only: bool = False,
    managed_only: bool = False,
) -> list[DayEventCount]:
    """Per-day event counts for a popup's calendar grid.

    Returns a compact list of ``{day, count}`` items so the portal
    calendar can render dots on days with events without fetching full
    event payloads.  ``day`` is formatted as ``YYYY-MM-DD`` in the
    popup's configured timezone.  Only published, non-cancelled events
    that pass visibility rules are counted.
    """
    from app.api.event_venue.router import _resolve_popup_timezone

    ensure_api_key_popup(token_payload, popup_id)
    events = crud.events_crud.find_in_range_expanded(
        db,
        popup_id=popup_id,
        start_after=start_after,
        start_before=start_before,
        # "My events" includes the manager's drafts/pending, matching the list
        # view's managed channel; otherwise only published events are counted.
        event_status=None if managed_only else EventStatus.PUBLISHED,
        search=search,
        tags=tags,
        track_ids=track_ids,
        venue_ids=venue_ids,
        managed_by_human_id=current_human.id if managed_only else None,
    )
    # Managed events are visible to the manager by definition, so skip the
    # owner/invite visibility filter for them (matching list_portal_events).
    if managed_only:
        visible = events
    else:
        # popup_id is required for the viewer's group ids; without it
        # group-private events counted in the list got no dot here.
        visible = _portal_visibility_filter(
            db, events, current_human.id, popup_id=popup_id
        )
    visible = [e for e in visible if e.status != EventStatus.CANCELLED]
    if rsvped_only:
        visible = _filter_rsvped_events(db, visible, current_human.id)

    # Drop events the human dismissed, matching list_portal_events, so a hidden
    # event never leaves a phantom dot on the grid. The calendar never surfaces
    # hidden events, so there is no include_hidden escape hatch here.
    from sqlmodel import select

    from app.api.event.models import EventHiddenByHuman

    hidden_ids = set(
        db.exec(
            select(EventHiddenByHuman.event_id).where(
                EventHiddenByHuman.human_id == current_human.id
            )
        ).all()
    )
    if hidden_ids:
        visible = [
            e
            for e in visible
            if e.id not in hidden_ids
            and (e.recurrence_master_id or e.id) not in hidden_ids
        ]

    tz = ZoneInfo(_resolve_popup_timezone(db, popup_id))
    day_counts: dict[str, int] = {}
    for e in visible:
        # Naive datetimes stored in DB are UTC (match _strip_tz convention).
        if e.start_time.tzinfo is None:
            aware = e.start_time.replace(tzinfo=ZoneInfo("UTC"))
        else:
            aware = e.start_time
        day_key = aware.astimezone(tz).strftime("%Y-%m-%d")
        day_counts[day_key] = day_counts.get(day_key, 0) + 1

    return [
        DayEventCount(day=day, count=count) for day, count in sorted(day_counts.items())
    ]


@router.get("/portal/events/{event_id}", response_model=EventPublic)
def get_portal_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    occurrence_start: datetime | None = None,
) -> EventPublic:
    """Fetch a single event for the portal.

    ``occurrence_start`` scopes the user's RSVP lookup to a specific
    instance of a recurring event so the detail page reflects the
    occurrence's status (not the series' first instance).
    """
    from sqlmodel import select

    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)

    from app.services.event_visibility import ensure_event_visible_to_human

    ensure_event_visible_to_human(db, event, current_human)

    from app.api.event_participant.models import EventParticipants

    rsvp_event_id = event.recurrence_master_id or event.id
    # RSVPs for recurring events are per-occurrence. When the detail page
    # lands on a series master without ?occ=, treat it as the first
    # occurrence (the master's own start_time IS the first occurrence's
    # dtstart) so we find the RSVP row the portal just created.
    if occurrence_start is None and event.rrule:
        occurrence_start = event.start_time
    rsvp_q = (
        select(EventParticipants.status)
        .where(EventParticipants.profile_id == current_human.id)
        .where(EventParticipants.event_id == rsvp_event_id)
    )
    if occurrence_start is None:
        rsvp_q = rsvp_q.where(
            EventParticipants.occurrence_start.is_(None)  # type: ignore[union-attr]
        )
    else:
        rsvp_q = rsvp_q.where(EventParticipants.occurrence_start == occurrence_start)
    rsvp = db.exec(rsvp_q).first()

    # Active-registration count for the capacity badge. Mirrors the "Event is
    # full" guard exactly: keys on this event's own id (the same path param the
    # register endpoint counts against, NOT the recurrence master) and the same
    # occurrence, counting non-cancelled rows with no privacy filtering. Keeps
    # the badge consistent with what registration actually allows, even for a
    # detached occurrence that carries its own capacity.
    from app.api.event_participant.crud import event_participants_crud

    attendee_count = event_participants_crud.count_active_for_event(
        db, event.id, occurrence_start=occurrence_start
    )

    pub = _to_public(event)
    updates: dict[str, object] = {"attendee_count": attendee_count}
    if rsvp:
        updates["my_rsvp_status"] = rsvp
    pub = pub.model_copy(update=updates)
    return _with_collaborators(db, pub, event)


@router.post("/portal/events/{event_id}/detach-occurrence", response_model=EventPublic)
def detach_portal_occurrence(
    event_id: uuid.UUID,
    payload: OccurrenceRef,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventPublic:
    """Materialize one managed recurring occurrence for an isolated edit."""
    from app.api.event.models import Events

    master = crud.events_crud.get(db, event_id)
    if not master:
        raise HTTPException(status_code=404, detail="Event not found")
    ensure_api_key_popup(token_payload, master.popup_id)
    if not _human_manages_event(master, current_human):
        raise HTTPException(
            status_code=403, detail="Only the event owner or host can edit"
        )
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, master.popup_id))
    if not master.rrule:
        raise HTTPException(status_code=400, detail="Event is not a recurring series")

    occ_start = payload.occurrence_start
    existing = crud.events_crud.get_detached_child(db, master.id, occ_start)
    if existing is not None:
        return _with_collaborators(db, _to_public(existing), existing)

    rule = parse_rrule(master.rrule)
    occurrences = (
        expand(
            dtstart=master.start_time,
            rule=rule,
            window_start=occ_start,
            window_end=occ_start,
            exdates=list(master.recurrence_exdates or []),
            max_occurrences=1,
            timezone=master.timezone,
        )
        if rule
        else []
    )
    if not any(occ == occ_start for occ in occurrences):
        raise HTTPException(
            status_code=400, detail="This is not a scheduled occurrence"
        )

    duration = master.end_time - master.start_time
    excluded = list(master.recurrence_exdates or [])
    if occ_start.isoformat() not in excluded:
        excluded.append(occ_start.isoformat())
    master.recurrence_exdates = excluded
    child = Events(
        **{
            column.name: getattr(master, column.name)
            for column in master.__table__.columns
            if column.name
            not in {
                "id",
                "created_at",
                "updated_at",
                "start_time",
                "end_time",
                "rrule",
                "recurrence_master_id",
                "recurrence_exdates",
            }
        },
        start_time=occ_start,
        end_time=occ_start + duration,
        rrule=None,
        recurrence_master_id=master.id,
        recurrence_exdates=[],
    )
    db.add(master)
    db.add(child)
    db.commit()
    db.refresh(child)

    from app.api.event_participant.crud import event_participants_crud

    event_participants_crud.repoint_occurrence_to_event(
        db, master.id, occ_start, child.id
    )
    from app.api.event_participant.check_in_crud import event_check_ins_crud

    event_check_ins_crud.repoint_occurrence_to_event(db, master.id, occ_start, child.id)
    db.commit()
    db.refresh(child)

    snapshot = build_event_snapshot(db, master)
    snapshot["occurrence_start"] = occ_start.isoformat()
    snapshot["detached_child_id"] = str(child.id)
    record_event_audit(
        db,
        event=master,
        action=EventAuditAction.OCCURRENCE_DETACHED,
        actor=actor_from_human(current_human),
        snapshot=snapshot,
    )
    return _with_collaborators(db, _to_public(child), child)


# ---------------------------------------------------------------------------
# Portal admin notes — same staff-only notes as the backoffice endpoints,
# reachable from the portal. Gated by CurrentPortalStaff (the logged-in human's
# email must match a backoffice User in the tenant), so regular hosts/community
# members get 403 and never see the notes. Not ownership-scoped: staff may
# annotate any event in the popup.
# ---------------------------------------------------------------------------


@router.get("/portal/events/{event_id}/admin-notes", response_model=EventAdminNotes)
def get_portal_event_admin_notes(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    _: CurrentPortalStaff,
    token_payload: CallerToken,
) -> EventAdminNotes:
    """Read an event's staff-only notes from the portal (staff humans only)."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    return EventAdminNotes(notes=event.admin_notes)


@router.put("/portal/events/{event_id}/admin-notes", response_model=EventAdminNotes)
def update_portal_event_admin_notes(
    event_id: uuid.UUID,
    payload: EventAdminNotes,
    db: HumanTenantSession,
    _: CurrentPortalStaff,
) -> EventAdminNotes:
    """Set an event's staff-only notes from the portal (staff humans only)."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    event.admin_notes = payload.notes
    db.add(event)
    db.commit()
    db.refresh(event)
    return EventAdminNotes(notes=event.admin_notes)


@router.post("/portal/events/{event_id}/hide", status_code=status.HTTP_204_NO_CONTENT)
def hide_portal_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> None:
    """Hide an event from the current human's portal.

    If the event is an expanded recurrence occurrence (virtual id like
    ``{master}_{ts}``), we can't persist it directly — hide the master
    instead. If it's a real exception override with a master, hide the
    master so all siblings disappear together.
    """
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)

    target_id = event.recurrence_master_id or event.id
    crud.hidden_by_human_crud.hide(
        db,
        tenant_id=current_human.tenant_id,
        human_id=current_human.id,
        event_id=target_id,
    )
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.HIDDEN,
        actor=actor_from_human(current_human),
        event_id=target_id,
    )


@router.delete("/portal/events/{event_id}/hide", status_code=status.HTTP_204_NO_CONTENT)
def unhide_portal_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> None:
    """Undo a prior hide."""
    event = crud.events_crud.get(db, event_id)
    # Fail closed for popup-scoped keys when the event can't be resolved.
    ensure_api_key_popup(token_payload, event.popup_id if event else None)
    target_id = event.recurrence_master_id or event.id if event else event_id
    crud.hidden_by_human_crud.unhide(
        db,
        human_id=current_human.id,
        event_id=target_id,
    )
    if event is not None:
        record_event_audit(
            db,
            event=event,
            action=EventAuditAction.UNHIDDEN,
            actor=actor_from_human(current_human),
            event_id=target_id,
        )


@router.post(
    "/portal/events", response_model=EventPublic, status_code=status.HTTP_201_CREATED
)
def create_portal_event(
    event_in: EventCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventPublic:
    from app.api.event.models import Events
    from app.api.event_settings.crud import event_settings_crud

    ensure_api_key_popup(token_payload, event_in.popup_id)

    settings = event_settings_crud.get_by_popup_id(db, event_in.popup_id)
    if settings and not settings.event_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Event creation is disabled for this popup",
        )
    if settings and settings.can_publish_event == "admin_only":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can create events for this popup",
        )

    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db, event_in.popup_id)
    ensure_popup_events_writable(popup)
    if popup is not None and not _calendar_fully_visible_or_404(
        db, popup.id, current_human.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Event creation is disabled for this popup",
        )
    _check_event_within_popup_window(
        popup,
        start_time=event_in.start_time,
        end_time=event_in.end_time,
        timezone=settings.timezone if settings else None,
    )

    # Portal events need a physical location: a venue or a custom location.
    # Online-only (meeting) events can no longer be created — existing ones
    # remain editable, and admin/backoffice creation stays unrestricted.
    if event_in.venue_id is None and not (
        event_in.custom_location_name and event_in.custom_location_name.strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Events must have a venue or a custom location.",
        )

    rrule_str = format_rrule(event_in.recurrence) if event_in.recurrence else None

    if event_in.venue_id is not None:
        _check_recurrence_conflicts(
            db,
            venue_id=event_in.venue_id,
            start_time=event_in.start_time,
            end_time=event_in.end_time,
            rrule_str=rrule_str,
            exdates=None,
            timezone=event_in.timezone,
        )

    # Groups-rework: validate group_id rules (T-gr-036..T-gr-038).
    # Portal path: creator_human_id is set so membership check is enforced.
    _validate_group_event_rules(
        db,
        group_id=event_in.group_id,
        event_invitations_provided=False,
        creator_human_id=current_human.id,
        popup_id=event_in.popup_id,
    )

    event_data = event_in.model_dump()
    event_data.pop("recurrence", None)
    # Defense-in-depth: the schema validator already rejects venue+custom
    # collisions, but if either side is set we still null out the other so
    # downstream code never sees both populated.
    if event_data.get("custom_location_name"):
        event_data["venue_id"] = None
    elif event_data.get("venue_id") is not None:
        event_data["custom_location_name"] = None
        event_data["custom_location_url"] = None
    event_data["rrule"] = rrule_str
    event_data["tenant_id"] = current_human.tenant_id
    event_data["owner_id"] = current_human.id

    # Reasons the event might need approval:
    #  1. Popup-level setting requires admin approval for human-created events.
    #  2. Venue is bookable only with admin approval (booking_mode).
    #  3. User requested ``max_participant`` larger than the venue capacity.
    # Custom-location events skip (2) and (3) (no venue), but (1) still
    # applies so admins keep moderation control over off-site portal events.
    requires_approval = False
    approval_reason = ""
    if settings is None or settings.events_require_approval:
        requires_approval = True
        approval_reason = "Event submissions require admin approval."
    venue = None
    if event_in.venue_id is not None:
        from app.api.event_venue import crud as venue_crud

        venue = venue_crud.event_venues_crud.get(db, event_in.venue_id)
        if venue:
            effective_mode = _resolve_effective_booking_mode(
                db, venue, event_in.start_time, event_in.end_time
            )
            if effective_mode == VenueBookingMode.APPROVAL_REQUIRED:
                requires_approval = True
                approval_reason = "Venue requires admin approval at the selected time."
        if (
            venue
            and venue.capacity
            and event_in.max_participant
            and event_in.max_participant > venue.capacity
        ):
            requires_approval = True
            approval_reason = (
                f"Requested max_participant ({event_in.max_participant}) "
                f"exceeds venue capacity ({venue.capacity})."
            )
        # Capacity left unset must not mean unlimited RSVPs on a
        # capacity-bound venue: default it to the venue's capacity.
        event_data["max_participant"] = _effective_max_participant(
            venue, event_data.get("max_participant")
        )

    if requires_approval:
        # Keep the visibility the creator chose so it survives the pending
        # state and is honored once approved. Hiding the still-pending event
        # from the public feed is handled by the status gate in
        # ``_portal_visibility_filter`` (non-published => managers only).
        event_data["status"] = EventStatus.PENDING_APPROVAL

    event = Events(**event_data)

    db.add(event)
    db.commit()
    db.refresh(event)

    if requires_approval:
        from app.api.popup.crud import popups_crud
        from app.services.approval_notify import notify_event_pending_approval

        popup = popups_crud.get(db, event.popup_id)
        run_async(
            notify_event_pending_approval,
            event,
            popup,
            settings,
            reason=approval_reason,
            db_session=db,
        )

    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.CREATED,
        actor=actor_from_human(current_human),
    )

    return _with_collaborators(db, _to_public(event), event)


@router.patch("/portal/events/{event_id}", response_model=EventPublic)
def update_portal_event(
    event_id: uuid.UUID,
    event_in: EventUpdate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    if not _human_manages_event(event, current_human):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event owner or host can edit",
        )

    if "status" in event_in.model_fields_set and event_in.status != event.status:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Event status can only be changed through approval or cancellation.",
        )

    from app.api.event_settings.crud import event_settings_crud
    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db, event.popup_id)
    ensure_popup_events_writable(popup)

    audit_before = build_event_snapshot(db, event)

    new_venue_id = (
        event_in.venue_id if event_in.venue_id is not None else event.venue_id
    )
    new_start = event_in.start_time or event.start_time
    new_end = event_in.end_time or event.end_time
    if new_end < new_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must not be before start_time",
        )
    timing_or_venue_changed = (
        event_in.venue_id is not None
        or event_in.start_time is not None
        or event_in.end_time is not None
    )
    if event_in.start_time is not None or event_in.end_time is not None:
        _check_event_within_popup_window(
            popup,
            start_time=new_start,
            end_time=new_end,
            timezone=event_settings_crud.get_popup_timezone(db, event.popup_id),
        )
    if new_venue_id is not None and timing_or_venue_changed:
        _check_recurrence_conflicts(
            db,
            venue_id=new_venue_id,
            start_time=new_start,
            end_time=new_end,
            rrule_str=event.rrule,
            exdates=list(event.recurrence_exdates or []),
            exclude_event_id=event.id,
            timezone=event_in.timezone or event.timezone,
        )

    # Transition: switching to a venue clears any prior custom location, and
    # switching to a custom location clears the prior venue. Rebuild via the
    # dump dict so the cleared fields are tracked as set.
    patch_dict = event_in.model_dump(exclude_unset=True)
    if patch_dict.get("venue_id") is not None:
        patch_dict["custom_location_name"] = None
        patch_dict["custom_location_url"] = None
    elif patch_dict.get("custom_location_name") is not None:
        patch_dict["venue_id"] = None

    # Venue/custom location is mandatory: block edits that would strip the
    # location from an event that has one. Events that are ALREADY
    # online-only (legacy meetings) stay editable as-is.
    if "venue_id" in patch_dict or "custom_location_name" in patch_dict:
        new_venue_id = patch_dict.get("venue_id", event.venue_id)
        new_custom_name = patch_dict.get(
            "custom_location_name", event.custom_location_name
        )
        had_location = (
            event.venue_id is not None or event.custom_location_name is not None
        )
        if (
            had_location
            and new_venue_id is None
            and not (new_custom_name and new_custom_name.strip())
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Events must have a venue or a custom location.",
            )

    # Portal edits have no approval gate for capacity (creation does), so
    # default unset capacity to the venue's AND clamp explicit values that
    # exceed it — otherwise an organizer could create within capacity and
    # silently raise it afterwards.
    if "venue_id" in patch_dict or "max_participant" in patch_dict:
        effective_venue_id = patch_dict.get("venue_id", event.venue_id)
        if effective_venue_id is not None:
            from app.api.event_venue import crud as venue_crud

            venue = venue_crud.event_venues_crud.get(db, effective_venue_id)
            requested = patch_dict.get("max_participant", event.max_participant)
            effective = _effective_max_participant(venue, requested, clamp=True)
            if effective != requested or "max_participant" in patch_dict:
                patch_dict["max_participant"] = effective

    # Re-approval on portal edits. Only the event's date/time or venue are
    # "sensitive": changing any of them re-triggers admin approval when the
    # resulting venue requires approval at the resulting time. Editing the
    # description or any other attribute never re-triggers approval, and
    # backoffice edits use a different handler so they are never gated. We only
    # escalate a live (``published``) event back to ``pending_approval`` here;
    # already-pending events are not re-notified.
    reapproval_reason: str | None = None
    if timing_or_venue_changed and event.status == EventStatus.PUBLISHED:
        reapproval_venue_id = patch_dict.get("venue_id", event.venue_id)
        if reapproval_venue_id is not None:
            from app.api.event_venue import crud as venue_crud

            reapproval_venue = venue_crud.event_venues_crud.get(db, reapproval_venue_id)
            if reapproval_venue and (
                _resolve_effective_booking_mode(
                    db, reapproval_venue, new_start, new_end
                )
                == VenueBookingMode.APPROVAL_REQUIRED
            ):
                patch_dict["status"] = EventStatus.PENDING_APPROVAL
                reapproval_reason = (
                    "Venue requires admin approval at the selected time."
                )

    # Moving a pending event to a different, freely bookable venue removes
    # the venue approval gate. Publish only if no popup/capacity gate remains.
    # Other edits and rejected/cancelled events must not auto-publish.
    if (
        event.status == EventStatus.PENDING_APPROVAL
        and patch_dict.get("venue_id") is not None
        and patch_dict["venue_id"] != event.venue_id
    ):
        from app.api.event_settings.crud import event_settings_crud
        from app.api.event_venue import crud as venue_crud

        settings = event_settings_crud.get_by_popup_id(db, event.popup_id)
        venue = venue_crud.event_venues_crud.get(db, patch_dict["venue_id"])
        capacity = patch_dict.get("max_participant", event.max_participant)
        if (
            settings is not None
            and not settings.events_require_approval
            and venue is not None
            and _resolve_effective_booking_mode(db, venue, new_start, new_end)
            == VenueBookingMode.FREE
            and not (venue.capacity and capacity and capacity > venue.capacity)
        ):
            patch_dict["status"] = EventStatus.PUBLISHED

    event_in = EventUpdate(**patch_dict)

    before = {
        "title": event.title,
        "start_time": event.start_time,
        "end_time": event.end_time,
        "venue_id": event.venue_id,
        "content": event.content,
        "custom_location_name": event.custom_location_name,
        "custom_location_url": event.custom_location_url,
        "meeting_url": event.meeting_url,
        "timezone": event.timezone,
        "rrule": event.rrule,
        "recurrence_exdates": event.recurrence_exdates,
    }
    updated = crud.events_crud.update(db, event, event_in)
    if _event_calendar_fields_changed(before, updated):
        run_async(_bump_and_dispatch_itip_update, db, updated, before=before)
    audit_after = build_event_snapshot(db, updated)
    record_event_audit(
        db,
        event=updated,
        action=EventAuditAction.UPDATED,
        actor=actor_from_human(current_human),
        snapshot=audit_after,
        changes=compute_changes(audit_before, audit_after),
    )
    if reapproval_reason:
        from app.api.event_settings.crud import event_settings_crud
        from app.api.popup.crud import popups_crud
        from app.services.approval_notify import notify_event_pending_approval

        settings = event_settings_crud.get_by_popup_id(db, updated.popup_id)
        popup = popups_crud.get(db, updated.popup_id)
        run_async(
            notify_event_pending_approval,
            updated,
            popup,
            settings,
            reason=reapproval_reason,
            db_session=db,
        )
    return _with_collaborators(db, _to_public(updated), updated)


@router.post("/portal/events/{event_id}/cancel", response_model=EventPublic)
def cancel_portal_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventPublic:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    if not _human_manages_event(event, current_human):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event owner or host can cancel",
        )
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    if event.status == EventStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Event is already cancelled",
        )

    cancel_update = EventUpdate(status=EventStatus.CANCELLED)
    updated = crud.events_crud.update(db, event, cancel_update)
    run_async(_bump_and_dispatch_itip_cancel, db, updated)
    # Cancel the RSVPs themselves (after dispatch, so attendees still get the
    # iTIP CANCEL): otherwise a later re-publish would resurface stale
    # registrations even though their calendar entry was removed.
    from app.api.event_participant.crud import event_participants_crud

    event_participants_crud.cancel_all_for_event(db, updated.id)
    record_event_audit(
        db,
        event=updated,
        action=EventAuditAction.CANCELLED,
        actor=actor_from_human(current_human),
    )
    return _to_public(updated)


@router.delete("/portal/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_portal_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> None:
    """Permanently delete an event (the whole series for a recurring master).

    Owner only: unlike edit/cancel, the host and collaborators can't delete,
    since it's irreversible. Never on an ended popup. Mirrors the admin
    ``DELETE /events/{id}``.
    """
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    if event.owner_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event owner can delete",
        )
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))

    # Send CANCEL to every attendee *before* we drop the row so they get a
    # clean tombstone in their calendar. A cancelled event already sent it.
    if event.status != EventStatus.CANCELLED:
        try:
            run_async(_bump_and_dispatch_itip_cancel, db, event)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "iTIP CANCEL on portal event delete {} failed: {}", event_id, exc
            )
    record_event_audit(
        db,
        event=event,
        action=EventAuditAction.DELETED,
        actor=actor_from_human(current_human),
        commit=False,
    )
    crud.events_crud.delete(db, event)


@router.get(
    "/portal/events/{event_id}/check-in-link",
    response_model=EventCheckInLink,
    summary="Portal URL an organizer shows as a QR for event check-in",
)
def get_portal_event_check_in_link(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    occurrence_start: datetime | None = None,
) -> EventCheckInLink:
    """Build the check-in URL for an event, for its managers only.

    The event's owner, its assigned host and its collaborators all get it,
    with or without an RSVP — they are running the event, not attending it.
    Everyone else gets 403, which is what the portal's QR panel keys on: it
    renders only when this call succeeds, so the gate is a server decision
    rather than a hidden div.

    ``host_display_name`` is a label shown to attendees and grants nothing.

    Not to be confused with the gathering's ticket self check-in QR
    (``/portal/{slug}/check-in``) — that one says "this person arrived at
    the popup", this one says "this person attended this event".
    """
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    ensure_api_key_popup(token_payload, event.popup_id)
    from app.services.event_visibility import ensure_event_visible_to_human

    ensure_event_visible_to_human(db, event, current_human)

    if not _human_id_manages_event(event, current_human.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event's host or collaborators can view the check-in QR",
        )
    # No QR outside self_checkin: the check-in endpoint would refuse it anyway,
    # so handing out the URL would only print a code that cannot work.
    if event.attendance_mode != AttendanceMode.SELF_CHECKIN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "qr_check_in_disabled",
                "message": "This event doesn't take check-in by QR.",
            },
        )

    from app.api.popup.crud import popups_crud
    from app.api.tenant.utils import get_portal_url

    popup = popups_crud.get(db, event.popup_id)
    if popup is None or popup.tenant is None:
        raise HTTPException(status_code=404, detail="Event not found")

    # Recurring series need the occurrence baked into the QR, otherwise the
    # scan would land on the master and record attendance for the wrong date.
    # A master reached without ?occ= is its own first occurrence.
    occ = occurrence_start
    if event.rrule and occ is None:
        occ = event.start_time

    base = get_portal_url(popup.tenant).rstrip("/")
    url = f"{base}/portal/{popup.slug}/events/{event.id}/check-in"
    if occ is not None:
        url = f"{url}?occ={quote(occ.isoformat(), safe='')}"
    return EventCheckInLink(url=url, occurrence_start=occ)


def _apply_attendance_mode(db, event, mode: AttendanceMode, actor) -> EventPublic:
    """Shared by the portal and backoffice attendance-mode endpoints."""
    from app.api.event_participant.attendance import set_attendance_mode

    before = event.attendance_mode
    if set_attendance_mode(db, event, mode):
        record_event_audit(
            db,
            event=event,
            action=EventAuditAction.UPDATED,
            actor=actor,
            changes={"attendance_mode": {"old": before.value, "new": mode.value}},
        )
    return _to_public(event)


@router.put(
    "/portal/events/{event_id}/attendance-mode",
    response_model=EventPublic,
    summary="Choose how attendance is taken for an event",
    # Portal sessions only: a third-party JWT must not reconfigure attendance.
    dependencies=[needs("portal:*")],
)
def update_portal_event_attendance_mode(
    event_id: uuid.UUID,
    body: EventAttendanceModeUpdate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> EventPublic:
    """Owner, assigned host or collaborators only; see ``set_attendance_mode``."""
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    ensure_api_key_popup(token_payload, event.popup_id)
    if not _human_manages_event(event, current_human):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event owner or host can change attendance",
        )
    from app.api.popup.crud import popups_crud

    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    return _with_collaborators(
        db,
        _apply_attendance_mode(
            db, event, body.attendance_mode, actor_from_human(current_human)
        ),
        event,
    )


@router.get(
    "/portal/events/{event_id}/ics",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Event iCalendar file",
            "content": {"text/calendar": {"schema": {"type": "string"}}},
        }
    },
)
def export_portal_event_ics(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> Response:
    event = crud.events_crud.get(db, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    ensure_api_key_popup(token_payload, event.popup_id)
    from app.services.event_visibility import ensure_event_visible_to_human

    ensure_event_visible_to_human(db, event, current_human)

    body = _render_ics(event)
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="event-{event.id}.ics"'},
    )
