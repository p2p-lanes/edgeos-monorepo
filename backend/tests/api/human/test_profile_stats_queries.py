"""What the profile stats read from the database stays small.

Neither the number of queries nor the rows fetched may grow with how many
people went to the same events.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session

from app.api.event.models import Events
from app.api.event.schemas import EventStatus
from app.api.event_participant.models import EventParticipants
from app.api.event_participant.schemas import ParticipantStatus
from app.api.event_venue.models import EventVenues, VenueExceptions
from app.api.human.crud import humans_crud
from app.api.human.models import Humans
from app.api.human.schemas import HumanProfileStats
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants


@dataclass
class Reads:
    statements: list[str] = field(default_factory=list)
    rows: int = 0


@contextmanager
def _recorded(db: Session) -> Iterator[Reads]:
    reads = Reads()

    def record(_conn, cursor, statement, _params, _context, _executemany) -> None:  # noqa: ANN001
        reads.statements.append(statement)
        reads.rows += max(cursor.rowcount, 0)

    engine = db.get_bind()
    event.listen(engine, "after_cursor_execute", record)
    try:
        yield reads
    finally:
        event.remove(engine, "after_cursor_execute", record)


def _human(db: Session, tenant: Tenants, first_name: str) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"{first_name.lower()}-{uuid.uuid4().hex[:8]}@test.com",
        first_name=first_name,
        last_name="Test",
        enriched_profile={"summary": "A long profile."},
    )
    db.add(human)
    db.flush()
    return human


def _world(
    db: Session, tenant: Tenants, *, events: int, peers: int
) -> tuple[uuid.UUID, uuid.UUID]:
    """The ids of a host and of someone who goes to everything they host.

    The host runs ``events`` one-off events and as many series, each series at
    a venue of its own that closes on one date. ``peers`` other people go too.
    """
    popup = Popups(
        tenant_id=tenant.id,
        name="Gathering",
        slug=f"profile-queries-{uuid.uuid4().hex[:8]}",
    )
    db.add(popup)
    db.flush()
    host = _human(db, tenant, "Host")
    guest = _human(db, tenant, "Guest")
    everyone = [guest, *(_human(db, tenant, f"Peer{i}") for i in range(peers))]
    first_day = datetime.now(UTC) - timedelta(days=30)

    hosted: list[Events] = []
    for i in range(events):
        venue = EventVenues(
            tenant_id=tenant.id, popup_id=popup.id, owner_id=host.id, title=f"Venue {i}"
        )
        db.add(venue)
        db.flush()
        start = first_day + timedelta(hours=i)
        db.add(
            VenueExceptions(
                tenant_id=tenant.id,
                venue_id=venue.id,
                start_datetime=start + timedelta(days=2),
                end_datetime=start + timedelta(days=2, hours=1),
                is_closed=True,
            )
        )
        common = {
            "tenant_id": tenant.id,
            "popup_id": popup.id,
            "start_time": start,
            "end_time": start + timedelta(minutes=45),
            "timezone": "UTC",
            "status": EventStatus.PUBLISHED,
        }
        hosted += [
            Events(title="One-off", owner_id=uuid.uuid4(), host_id=host.id, **common),
            Events(
                title="Series",
                owner_id=host.id,
                host_display_name="Host Test",
                venue_id=venue.id,
                rrule="FREQ=DAILY;COUNT=5",
                **common,
            ),
        ]
    db.add_all(hosted)
    db.flush()
    db.add_all(
        EventParticipants(
            tenant_id=tenant.id,
            event_id=target.id,
            profile_id=person.id,
            status=ParticipantStatus.CHECKED_IN,
            occurrence_start=target.start_time if target.rrule else None,
        )
        for target in hosted
        for person in everyone
    )
    db.commit()
    return host.id, guest.id


def _read(db: Session, human_id: uuid.UUID) -> tuple[HumanProfileStats, Reads]:
    # A session of its own, so nothing is already loaded.
    with Session(db.get_bind()) as session, _recorded(session) as reads:
        stats = humans_crud.get_profile_stats(session, human_id)
    return stats, reads


@pytest.mark.parametrize("person", [0, 1], ids=["host", "guest"])
def test_query_count_does_not_grow_with_events_series_or_people(
    db: Session, tenant_a: Tenants, person: int
) -> None:
    _, small = _read(db, _world(db, tenant_a, events=2, peers=2)[person])
    stats, large = _read(db, _world(db, tenant_a, events=6, peers=8)[person])

    # Six one-offs, and six series; the host's lose one date of five each.
    assert (stats.events_hosted, stats.events_attended) == [(30, 0), (0, 12)][person]
    assert len(large.statements) == len(small.statements), large.statements


@pytest.mark.parametrize("person", [0, 1], ids=["host", "guest"])
def test_rows_read_do_not_grow_with_the_people_met(
    db: Session, tenant_a: Tenants, person: int
) -> None:
    # Both have more people than the ranking shows.
    _, few = _read(db, _world(db, tenant_a, events=3, peers=6)[person])
    stats, many = _read(db, _world(db, tenant_a, events=3, peers=20)[person])

    ranking = (
        stats.most_active_attendees_of_hosted_events
        if person == 0
        else stats.most_shared_attendees
    )
    assert [ranked.event_count for ranked in ranking] == [6] * 5
    assert many.rows == few.rows


def test_enriched_profiles_are_not_read(db: Session, tenant_a: Tenants) -> None:
    for human_id in _world(db, tenant_a, events=1, peers=1):
        _, reads = _read(db, human_id)
        assert "enriched_profile" not in "\n".join(reads.statements)
