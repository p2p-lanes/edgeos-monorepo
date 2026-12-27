"""Stats for a human's own profile page, computed on read.

Every number on the page comes from here, so the rules that decide what
counts live in one place:

- **Gatherings** count when the person holds an active ticket. An ended
  gathering whose tickets are not on record (none at all, or flagged with
  ``Popups.tickets_incomplete``) also counts for people whose application was
  accepted.
- **Days** are the days those tickets cover, summed over ended gatherings.
- **Events** count per occurrence, attending and hosting alike. See
  ``_counts_as_attended`` and ``_event_host_id``.
"""

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from heapq import nsmallest

from sqlalchemy import DateTime, Row, String, and_, cast, or_
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, func, select

from app.api.human.models import Humans
from app.api.human.schemas import (
    HumanProfileStats,
    HumanProfileStatsPerson,
    HumanProfileStatsPopup,
    HumanProfileStatsSharedEvent,
)
from app.api.product.schemas import CATEGORY_TICKET, TicketDuration
from app.utils.calendar_date import start_of_day

# Durations used to be product categories of their own, so units sold back
# then keep "day", "week" or "month" as their category snapshot.
_TICKET_SNAPSHOTS = [CATEGORY_TICKET, *(duration.value for duration in TicketDuration)]

_TOP_PEOPLE = 5

# One date of an event: its id and when that date starts.
_Occurrence = tuple[uuid.UUID, datetime]


def build_profile_stats(
    session: Session, human_id: uuid.UUID, now: datetime | None = None
) -> HumanProfileStats:
    now = now or datetime.now(UTC)
    popups = _popups(session, human_id, now)
    return HumanProfileStats(
        popups=popups,
        total_days=sum(popup.total_days for popup in popups if popup.ended),
        **_event_stats(session, human_id, now),
    )


# ---------------------------------------------------------------------------
# Gatherings
# ---------------------------------------------------------------------------


def _popups(
    session: Session, human_id: uuid.UUID, now: datetime
) -> list[HumanProfileStatsPopup]:
    from app.api.attendee.models import AttendeeProducts, Attendees
    from app.api.event_settings.crud import event_settings_crud
    from app.api.popup.models import Popups
    from app.api.popup.schemas import PopupStatus
    from app.api.popup.status import is_popup_past_last_day

    units: dict[uuid.UUID, list[AttendeeProducts]] = defaultdict(list)
    for popup_id, unit in session.exec(
        select(Attendees.popup_id, AttendeeProducts)
        .join(AttendeeProducts, col(AttendeeProducts.attendee_id) == Attendees.id)
        .where(
            Attendees.human_id == human_id,
            col(AttendeeProducts.revoked_at).is_(None),
            col(AttendeeProducts.product_category_snapshot).in_(_TICKET_SNAPSHOTS),
        )
        .options(selectinload(AttendeeProducts.product))  # type: ignore[arg-type]
    ):
        units[popup_id].append(unit)

    ticketless_ids = _accepted_where_tickets_are_missing(session, human_id) - set(units)
    popup_ids = set(units) | ticketless_ids
    if not popup_ids:
        return []

    timezones = event_settings_crud.get_popup_timezones(session, popup_ids)
    stats: list[HumanProfileStatsPopup] = []
    for popup in session.exec(select(Popups).where(col(Popups.id).in_(popup_ids))):
        timezone = timezones.get(popup.id, "UTC")
        ended = popup.status == PopupStatus.ended or is_popup_past_last_day(
            popup, now, timezone=timezone
        )
        # Before it ends, a gathering with no tickets may just not have sold
        # any yet, so being accepted says nothing about going.
        if popup.id in ticketless_ids and not ended:
            continue
        stats.append(
            HumanProfileStatsPopup(
                popup_id=popup.id,
                popup_name=popup.name,
                start_date=popup.start_date,
                end_date=popup.end_date,
                timezone=timezone,
                ended=ended,
                location=popup.location,
                image_url=popup.image_url,
                total_days=_ticket_days(units[popup.id], _duration_days(popup)),
            )
        )
    return stats


def _accepted_where_tickets_are_missing(
    session: Session, human_id: uuid.UUID
) -> set[uuid.UUID]:
    """Gatherings that accepted this person and lack ticket records.

    Either nobody has a ticket there, or the organizer flagged them as
    incomplete.
    """
    from app.api.application.models import Applications
    from app.api.application.schemas import ApplicationStatus
    from app.api.attendee.models import AttendeeProducts, Attendees
    from app.api.popup.models import Popups

    has_tickets = (
        select(AttendeeProducts.id)
        .join(Attendees, col(Attendees.id) == AttendeeProducts.attendee_id)
        .where(
            Attendees.popup_id == Applications.popup_id,
            col(AttendeeProducts.product_category_snapshot).in_(_TICKET_SNAPSHOTS),
        )
        .correlate(Applications)
        .exists()
    )
    return set(
        session.exec(
            select(Applications.popup_id)
            .join(Popups, col(Popups.id) == Applications.popup_id)
            .where(
                Applications.human_id == human_id,
                Applications.status == ApplicationStatus.ACCEPTED.value,
                or_(col(Popups.tickets_incomplete).is_(True), ~has_tickets),
            )
        ).all()
    )


def _duration_days(popup) -> int | None:  # noqa: ANN001
    if popup.start_date is None or popup.end_date is None:
        return None
    return max((popup.end_date - popup.start_date).days + 1, 0)


def _ticket_days(units: Iterable, popup_days: int | None) -> int:
    """Days covered by these ticket units, capped at the gathering's length.

    Day passes add up. A week or month pass names a specific stretch, so a
    second unit of the same product (bought for someone else) adds no days.
    """
    total = 0
    stretches: set[uuid.UUID] = set()
    for unit in units:
        duration = unit.product.duration_type
        if duration == TicketDuration.FULL and popup_days is not None:
            return popup_days
        if duration == TicketDuration.DAY:
            total += 1
        elif (
            duration in (TicketDuration.WEEK, TicketDuration.MONTH)
            and unit.product_id not in stretches
        ):
            stretches.add(unit.product_id)
            total += 7 if duration == TicketDuration.WEEK else 30
    return total if popup_days is None else min(total, popup_days)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def _event_stats(session: Session, human_id: uuid.UUID, now: datetime) -> dict:
    from app.api.event.models import Events
    from app.api.event.schemas import EventStatus
    from app.api.event_participant.models import EventParticipants

    attendance = session.exec(
        select(EventParticipants, Events)
        .join(Events, col(Events.id) == EventParticipants.event_id)
        .where(
            EventParticipants.profile_id == human_id,
            _counts_as_attended(now),
            Events.status == EventStatus.PUBLISHED,
        )
    ).all()
    organized = session.exec(
        select(Events).where(
            or_(col(Events.host_id) == human_id, col(Events.owner_id) == human_id),
            Events.status == EventStatus.PUBLISHED,
        )
    ).all()

    events = {event.id: event for _participant, event in attendance}
    events.update({event.id: event for event in organized})
    host_ids = _host_ids(session, events.values())

    own = {
        _occurrence(participant, event): event
        for participant, event in attendance
        if host_ids[event.id] != human_id
    }
    hosted_ids = {event.id for event in organized if host_ids[event.id] == human_id}
    hosted = _hosted_occurrences(session, [events[i] for i in hosted_ids], now)

    attendees = _attendees_by_occurrence(
        session, {event_id for event_id, _start in own} | hosted_ids, human_id, now
    )
    shared: Counter[str] = Counter()
    hosted_attendance: Counter[str] = Counter()
    for occurrence, person_ids in attendees.items():
        event_id, _start = occurrence
        if event_id in hosted_ids:
            # Someone was there, so it was hosted, even if the series was
            # rescheduled since or the event is still running.
            hosted.add(occurrence)
            hosted_attendance.update(person_ids)
        elif occurrence in own:
            person_ids.discard(str(host_ids[event_id]))
            shared.update(person_ids)

    top_shared, top_hosted = _top(shared), _top(hosted_attendance)
    people = _people(session, {*top_shared, *top_hosted})
    themes = Counter(tag for event in own.values() for tag in set(event.tags or []))
    return {
        "events_attended": len(own),
        "events_hosted": len(hosted),
        "hosted_attendees_count": len(hosted_attendance),
        "top_event_theme": min(
            themes, key=lambda tag: (-themes[tag], tag.casefold()), default=None
        ),
        "most_shared_attendees": [
            _person(
                people[person_id],
                shared[person_id],
                [
                    (start, event)
                    for (event_id, start), event in own.items()
                    if person_id in attendees.get((event_id, start), ())
                ],
            )
            for person_id in top_shared
            if person_id in people
        ],
        "most_active_attendees_of_hosted_events": [
            _person(people[person_id], hosted_attendance[person_id])
            for person_id in top_hosted
            if person_id in people
        ],
    }


def _attendees_by_occurrence(
    session: Session, event_ids: set[uuid.UUID], human_id: uuid.UUID, now: datetime
) -> dict[_Occurrence, set[str]]:
    """Who else attended each date of these events.

    Grouped in the database: someone active meets thousands of participations,
    and only their counts and a few names are shown. People are identified by
    text because it is cheaper to read and count than UUID objects.

    Deleted people leave their participations behind: a date only they
    attended is listed, with nobody in it.
    """
    from app.api.event.models import Events
    from app.api.event_participant.models import EventParticipants

    if not event_ids:
        return {}
    start = func.coalesce(EventParticipants.occurrence_start, Events.start_time)
    rows = session.exec(
        select(
            EventParticipants.event_id,
            start,
            func.array_agg(cast(EventParticipants.profile_id, String)).filter(
                col(Humans.id).is_not(None)
            ),
        )
        .join(Events, col(Events.id) == EventParticipants.event_id)
        .outerjoin(Humans, col(Humans.id) == EventParticipants.profile_id)
        .where(
            col(EventParticipants.event_id).in_(event_ids),
            _counts_as_attended(now),
            EventParticipants.profile_id != human_id,
        )
        .group_by(col(EventParticipants.event_id), start)
    ).all()
    return {
        (event_id, _aware(started)): set(person_ids or [])
        for event_id, started, person_ids in rows
    }


def _counts_as_attended(now: datetime):
    """SQL condition: this participation counts as attending.

    An RSVP counts once its occurrence has ended, whether or not the event
    takes attendance, unless that date was removed from its series: skipping a
    date leaves its RSVPs registered. A check-in counts right away, with or
    without an RSVP.
    Requires ``Events`` joined to ``EventParticipants``.
    """
    from app.api.event.models import Events
    from app.api.event_participant.models import EventParticipants
    from app.api.event_participant.schemas import ParticipantStatus

    # A recurring master's times describe its first instance only, so its
    # duration is carried onto the occurrence.
    occurrence_end = func.coalesce(
        EventParticipants.occurrence_start, Events.start_time
    ) + (col(Events.end_time) - col(Events.start_time))
    exdate = func.jsonb_array_elements_text(
        col(Events.recurrence_exdates)
    ).column_valued("exdate")
    date_removed = (
        select(1)
        .where(
            cast(exdate, DateTime(timezone=True))
            == col(EventParticipants.occurrence_start)
        )
        .correlate(Events, EventParticipants)
        .exists()
    )
    return or_(
        col(EventParticipants.status) == ParticipantStatus.CHECKED_IN,
        and_(
            col(EventParticipants.status) == ParticipantStatus.REGISTERED,
            occurrence_end <= now,
            ~date_removed,
        ),
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _occurrence(participant, event) -> _Occurrence:  # noqa: ANN001
    """The date attended.

    An RSVP taken before a one-off event became a series carries no
    occurrence; it is the same date as the first one of the series.
    """
    return event.id, _aware(participant.occurrence_start or event.start_time)


def _hosted_occurrences(
    session: Session, events: list, now: datetime
) -> set[_Occurrence]:
    """The dates of these events that took place and are over."""
    from app.api.event_venue.models import VenueExceptions
    from app.api.popup.models import Popups

    series = [event for event in events if event.rrule]
    popup_ids = {event.popup_id for event in series}
    last_days = dict(
        session.exec(
            select(Popups.id, Popups.end_date).where(col(Popups.id).in_(popup_ids))
        ).all()
        if popup_ids
        else []
    )
    venue_ids = {event.venue_id for event in series if event.venue_id is not None}
    closures: dict[uuid.UUID, list[VenueExceptions]] = defaultdict(list)
    if venue_ids:
        for closure in session.exec(
            select(VenueExceptions).where(
                col(VenueExceptions.venue_id).in_(venue_ids),
                col(VenueExceptions.is_closed).is_(True),
            )
        ):
            closures[closure.venue_id].append(closure)
    return {
        (event.id, start)
        for event in events
        for start in _ended_starts(
            session,
            event,
            last_days.get(event.popup_id),
            closures[event.venue_id],
            now,
        )
    }


def _ended_starts(
    session: Session,
    event,  # noqa: ANN001
    popup_last_day: date | None,
    closures: list,
    now: datetime,
) -> list[datetime]:
    from app.api.event.crud import closed_occurrence_starts
    from app.api.event.recurrence import HARD_MAX_OCCURRENCES, expand, parse_rrule

    start = _aware(event.start_time)
    duration = _aware(event.end_time) - start
    rule = parse_rrule(event.rrule) if event.rrule else None
    if rule is None:
        return [start] if start + duration <= now else []

    # As in the calendar, a series stops with its gathering, even when its rule
    # never ends, and skips the dates its venue is closed.
    until = now - duration
    if popup_last_day is not None:
        day_after = start_of_day(popup_last_day + timedelta(days=1), event.timezone)
        until = min(until, day_after - timedelta(microseconds=1))
    starts = [
        _aware(occurrence)
        for occurrence in expand(
            dtstart=start,
            rule=rule,
            window_end=until,
            exdates=event.recurrence_exdates,
            max_occurrences=HARD_MAX_OCCURRENCES,
            timezone=event.timezone,
        )
    ]
    closed = closed_occurrence_starts(
        session,
        venue_id=event.venue_id,
        starts=starts,
        duration=duration,
        closures=closures,
    )
    return [s for s in starts if s.astimezone(UTC).replace(tzinfo=None) not in closed]


def _host_ids(session: Session, events: Iterable) -> dict[uuid.UUID, uuid.UUID | None]:
    events = list(events)
    owner_ids = {event.owner_id for event in events if event.host_id is None}
    owners = {
        owner.id: owner
        for owner in session.exec(
            select(
                col(Humans.id),
                col(Humans.first_name),
                col(Humans.last_name),
                col(Humans.email),
            ).where(col(Humans.id).in_(owner_ids))
        )
    }
    return {
        event.id: _event_host_id(event, owners.get(event.owner_id)) for event in events
    }


def _event_host_id(event, owner: Row | None) -> uuid.UUID | None:  # noqa: ANN001
    """The human hosting ``event``, if it is known who that is.

    ``host_id`` is only set when the host was picked from the directory. The
    event form fills in the creator's own name without it, so otherwise the
    owner is the host when the event is displayed under their name. An owner
    who posted it under someone else's name, or the gathering's, is not.
    """
    if event.host_id is not None:
        return event.host_id
    if owner is None:
        return None
    displayed = _normalized(event.host_display_name)
    first, last = _normalized(owner.first_name), _normalized(owner.last_name)
    full = f"{first} {last}".strip()
    if displayed and displayed in {full, first, _normalized(owner.email)}:
        return owner.id
    # "Ana Pérez & friends"
    if first and last and full in displayed:
        return owner.id
    return None


def _normalized(value: str | None) -> str:
    return " ".join((value or "").split()).casefold()


def _top(counts: Counter[str]) -> list[str]:
    return nsmallest(_TOP_PEOPLE, counts, key=lambda person: (-counts[person], person))


def _people(session: Session, human_ids: set[str]) -> dict[str, Row]:
    if not human_ids:
        return {}
    return {
        str(person.id): person
        for person in session.exec(
            select(
                col(Humans.id),
                col(Humans.first_name),
                col(Humans.last_name),
                col(Humans.picture_url),
            ).where(col(Humans.id).in_([uuid.UUID(i) for i in human_ids]))
        )
    }


def _person(
    person: Row, event_count: int, shared: Iterable = ()
) -> HumanProfileStatsPerson:
    """A ranked person, with the ``(start, event)`` pairs shared with them."""
    return HumanProfileStatsPerson(
        human_id=person.id,
        name=" ".join(part for part in (person.first_name, person.last_name) if part)
        or "Unknown",
        picture_url=person.picture_url,
        event_count=event_count,
        shared_events=sorted(
            (
                HumanProfileStatsSharedEvent(
                    event_id=event.id,
                    title=event.title,
                    start_time=start,
                    timezone=event.timezone,
                )
                for start, event in shared
            ),
            key=lambda item: (item.start_time, item.title),
            reverse=True,
        ),
    )
