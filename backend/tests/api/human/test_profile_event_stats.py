import uuid
from datetime import UTC, datetime, timedelta

from sqlmodel import Session

from app.api.event.models import Events
from app.api.event.schemas import EventStatus
from app.api.event_participant.models import EventParticipants
from app.api.event_participant.schemas import ParticipantStatus
from app.api.human.crud import humans_crud
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from tests._flow_helpers import application_flow_id


def _human(db: Session, tenant: Tenants, first_name: str) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"{first_name.lower()}-{uuid.uuid4().hex[:8]}@test.com",
        first_name=first_name,
        last_name="Test",
    )
    db.add(human)
    db.flush()
    return human


def test_profile_event_stats_count_checkins_and_human_host_only(
    db: Session, tenant_a: Tenants
) -> None:
    popup = Popups(
        tenant_id=tenant_a.id,
        name="Profile stats popup",
        slug=f"profile-stats-{uuid.uuid4().hex[:8]}",
    )
    second_popup = Popups(
        tenant_id=tenant_a.id,
        name="Second profile stats popup",
        slug=f"profile-stats-second-{uuid.uuid4().hex[:8]}",
    )
    host = _human(db, tenant_a, "Host")
    attendee = _human(db, tenant_a, "Attendee")
    other_host = _human(db, tenant_a, "Other host")
    creator_only = _human(db, tenant_a, "Creator")
    db.add_all([popup, second_popup])
    db.flush()

    def event(
        title: str,
        *,
        owner_id: uuid.UUID,
        host_id=None,
        event_popup: Popups = popup,
        tags: list[str] | None = None,
    ) -> Events:
        start = datetime(2030, 1, 1, 10, tzinfo=UTC)
        return Events(
            tenant_id=tenant_a.id,
            popup_id=event_popup.id,
            owner_id=owner_id,
            host_id=host_id,
            title=title,
            start_time=start,
            end_time=start + timedelta(hours=1),
            timezone="UTC",
            tags=tags or [],
            status=EventStatus.PUBLISHED,
        )

    hosted_event = event("Hosted event", owner_id=uuid.uuid4(), host_id=host.id)
    cross_popup_event = event(
        "Cross-popup hosted event",
        owner_id=uuid.uuid4(),
        host_id=host.id,
        event_popup=second_popup,
    )
    attended_cross_popup_event = event(
        "Attended cross-popup event",
        owner_id=uuid.uuid4(),
        host_id=other_host.id,
        event_popup=second_popup,
        tags=["AI"],
    )
    owner_created_event = event("Owner-only event", owner_id=creator_only.id)
    db.add_all(
        [
            hosted_event,
            cross_popup_event,
            attended_cross_popup_event,
            owner_created_event,
        ]
    )
    db.flush()
    db.add_all(
        [
            EventParticipants(
                tenant_id=tenant_a.id,
                event_id=hosted_event.id,
                profile_id=attendee.id,
                status=ParticipantStatus.CHECKED_IN,
            ),
            EventParticipants(
                tenant_id=tenant_a.id,
                event_id=cross_popup_event.id,
                profile_id=attendee.id,
                status=ParticipantStatus.CHECKED_IN,
            ),
            EventParticipants(
                tenant_id=tenant_a.id,
                event_id=attended_cross_popup_event.id,
                profile_id=host.id,
                status=ParticipantStatus.CHECKED_IN,
            ),
            EventParticipants(
                tenant_id=tenant_a.id,
                event_id=attended_cross_popup_event.id,
                profile_id=attendee.id,
                status=ParticipantStatus.CHECKED_IN,
            ),
            EventParticipants(
                tenant_id=tenant_a.id,
                event_id=owner_created_event.id,
                profile_id=creator_only.id,
                status=ParticipantStatus.REGISTERED,
            ),
        ]
    )
    db.commit()

    host_stats = humans_crud.get_profile_stats(db, host.id)
    assert host_stats.events_attended == 1
    assert host_stats.events_hosted == 2
    assert host_stats.hosted_attendees_count == 1
    assert host_stats.top_event_theme == "AI"
    assert [
        (person.human_id, person.event_count)
        for person in host_stats.most_shared_attendees
    ] == [(attendee.id, 1)]
    assert [
        (event.title, event.timezone)
        for event in host_stats.most_shared_attendees[0].shared_events
    ] == [("Attended cross-popup event", "UTC")]
    assert [
        (person.human_id, person.event_count)
        for person in host_stats.most_active_attendees_of_hosted_events
    ] == [(attendee.id, 2)]

    owner_stats = humans_crud.get_profile_stats(db, other_host.id)
    assert owner_stats.events_attended == 0
    assert owner_stats.events_hosted == 1

    creator_stats = humans_crud.get_profile_stats(db, creator_only.id)
    assert creator_stats.events_hosted == 0


def test_profile_event_stats_count_rsvps_of_ended_occurrences(
    db: Session, tenant_a: Tenants
) -> None:
    popup = Popups(
        tenant_id=tenant_a.id,
        name="RSVP stats popup",
        slug=f"rsvp-stats-{uuid.uuid4().hex[:8]}",
    )
    host = _human(db, tenant_a, "Host")
    me = _human(db, tenant_a, "Me")
    peer = _human(db, tenant_a, "Peer")
    db.add(popup)
    db.flush()

    now = datetime.now(UTC)

    def event(title: str, start: datetime, rrule: str | None = None) -> Events:
        return Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=uuid.uuid4(),
            host_id=host.id,
            title=title,
            start_time=start,
            end_time=start + timedelta(hours=1),
            timezone="UTC",
            rrule=rrule,
            status=EventStatus.PUBLISHED,
        )

    past = event("Past", now - timedelta(days=2))
    cancelled = event("Cancelled RSVP", now - timedelta(days=2))
    ongoing = event("Ongoing", now - timedelta(minutes=30))
    future = event("Future", now + timedelta(days=2))
    series = event("Series", now - timedelta(days=3), "FREQ=DAILY;COUNT=10")
    removed = series.start_time + timedelta(days=2)
    series.recurrence_exdates = [removed.isoformat()]
    db.add_all([past, cancelled, ongoing, future, series])
    db.flush()

    def rsvp(
        target: Events,
        human: Humans,
        status: ParticipantStatus = ParticipantStatus.REGISTERED,
        occurrence_start: datetime | None = None,
    ) -> EventParticipants:
        return EventParticipants(
            tenant_id=tenant_a.id,
            event_id=target.id,
            profile_id=human.id,
            status=status,
            occurrence_start=occurrence_start,
        )

    first, second = series.start_time, series.start_time + timedelta(days=1)
    upcoming = series.start_time + timedelta(days=5)
    db.add_all(
        [
            # Counts: both RSVP'd and it ended; a check-in is not needed, and
            # an RSVP matches someone else's check-in.
            rsvp(past, me),
            rsvp(past, peer, ParticipantStatus.CHECKED_IN),
            # Never count: withdrawn, still running, or yet to happen.
            rsvp(cancelled, me, ParticipantStatus.CANCELLED),
            rsvp(cancelled, peer),
            rsvp(ongoing, me),
            rsvp(ongoing, peer),
            rsvp(future, me),
            rsvp(future, peer),
            # Same series: only the shared, already ended date is in common.
            rsvp(series, me, occurrence_start=first),
            rsvp(series, peer, occurrence_start=first),
            rsvp(series, me, occurrence_start=second),
            # A date removed from the series never happened.
            rsvp(series, me, occurrence_start=removed),
            rsvp(series, peer, occurrence_start=removed),
            rsvp(series, me, occurrence_start=upcoming),
            rsvp(series, peer, occurrence_start=upcoming),
        ]
    )
    db.commit()

    stats = humans_crud.get_profile_stats(db, me.id)
    assert stats.events_attended == 3
    assert [
        (person.human_id, person.event_count) for person in stats.most_shared_attendees
    ] == [(peer.id, 2)]
    assert [e.title for e in stats.most_shared_attendees[0].shared_events] == [
        "Past",
        "Series",
    ]

    host_stats = humans_crud.get_profile_stats(db, host.id)
    assert host_stats.hosted_attendees_count == 2
    assert {
        person.human_id: person.event_count
        for person in host_stats.most_active_attendees_of_hosted_events
    } == {me.id: 3, peer.id: 3}


def test_active_ticket_check_is_scoped_to_popup_and_ignores_revoked_units(
    db: Session, tenant_a: Tenants
) -> None:
    from app.api.attendee.models import AttendeeProducts, Attendees
    from app.api.attendee_category.crud import attendee_categories_crud
    from app.api.product.models import Products
    from app.api.product.schemas import CATEGORY_TICKET, TicketDuration

    popup = Popups(
        tenant_id=tenant_a.id,
        name="Ticket profile popup",
        slug=f"profile-ticket-{uuid.uuid4().hex[:8]}",
    )
    other_popup = Popups(
        tenant_id=tenant_a.id,
        name="Other popup",
        slug=f"other-ticket-{uuid.uuid4().hex[:8]}",
    )
    human = _human(db, tenant_a, "Ticket owner")
    db.add_all([popup, other_popup])
    db.flush()
    flow_id = application_flow_id(db, popup.id)
    category = attendee_categories_crud.get_primary_for_flow(db, flow_id)
    assert category is not None
    category.directory_eligible = True
    product = Products(
        tenant_id=tenant_a.id,
        popup_id=popup.id,
        name="Pass",
        slug=f"pass-{uuid.uuid4().hex[:8]}",
        price=0,
        category=CATEGORY_TICKET,
        duration_type=TicketDuration.FULL,
    )
    db.add_all([category, product])
    db.flush()
    attendee = Attendees(
        tenant_id=tenant_a.id,
        popup_id=popup.id,
        human_id=human.id,
        category_id=category.id,
        name="Ticket owner",
        email=human.email,
    )
    db.add(attendee)
    db.commit()

    assert humans_crud.has_active_ticket(db, human.id, popup.id) is False
    assert humans_crud.has_active_ticket(db, human.id, other_popup.id) is False

    ticket = AttendeeProducts(
        tenant_id=tenant_a.id,
        attendee_id=attendee.id,
        product_id=product.id,
        check_in_code=uuid.uuid4().hex[:10].upper(),
        product_category_snapshot=CATEGORY_TICKET,
    )
    db.add(ticket)
    db.commit()

    assert humans_crud.has_active_ticket(db, human.id, popup.id) is True
    assert humans_crud.has_active_ticket(db, human.id, other_popup.id) is False

    ticket.revoked_at = datetime.now(UTC)
    db.add(ticket)
    db.commit()
    assert humans_crud.has_active_ticket(db, human.id, popup.id) is False
