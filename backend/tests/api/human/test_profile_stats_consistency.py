"""Which gatherings, days, hosts and people the profile stats count."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.attendee_category.crud import attendee_categories_crud
from app.api.event.models import Events
from app.api.event.schemas import EventStatus
from app.api.event_participant.models import EventParticipants
from app.api.event_participant.schemas import ParticipantStatus
from app.api.event_venue.models import EventVenues, VenueExceptions
from app.api.human.crud import humans_crud
from app.api.human.models import Humans
from app.api.human.schemas import HumanProfileStatsPopup
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.product.models import Products
from app.api.product.schemas import CATEGORY_TICKET, TicketDuration
from app.api.tenant.models import Tenants
from tests._flow_helpers import application_flow_id

NOW = datetime.now(UTC)


class World:
    """Builds rows for one tenant and reads one person's stats back."""

    def __init__(self, db: Session, tenant: Tenants) -> None:
        self.db = db
        self.tenant = tenant

    def _add(self, row):  # noqa: ANN001, ANN202
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def human(self, first_name: str = "Ana", last_name: str = "Pérez") -> Humans:
        return self._add(
            Humans(
                tenant_id=self.tenant.id,
                email=f"human-{uuid.uuid4().hex[:8]}@test.com",
                first_name=first_name,
                last_name=last_name,
            )
        )

    def popup(self, *, starts: int = -20, days: int = 10, **fields) -> Popups:
        """A gathering of ``days`` days starting ``starts`` days from now."""
        start = NOW + timedelta(days=starts)
        return self._add(
            Popups(
                tenant_id=self.tenant.id,
                name="Gathering",
                slug=f"gathering-{uuid.uuid4().hex[:8]}",
                start_date=start,
                end_date=start + timedelta(days=days - 1),
                **{"status": PopupStatus.active, **fields},
            )
        )

    def product(
        self, popup: Popups, duration: TicketDuration, category: str = CATEGORY_TICKET
    ) -> Products:
        return self._add(
            Products(
                tenant_id=self.tenant.id,
                popup_id=popup.id,
                name="Pass",
                slug=f"pass-{uuid.uuid4().hex[:8]}",
                price=0,
                category=category,
                duration_type=duration,
            )
        )

    def attendee(self, popup: Popups, human: Humans) -> Attendees:
        category = attendee_categories_crud.get_primary_for_flow(
            self.db, application_flow_id(self.db, popup.id)
        )
        assert category is not None
        return self._add(
            Attendees(
                tenant_id=self.tenant.id,
                popup_id=popup.id,
                human_id=human.id,
                category_id=category.id,
                name="Attendee",
                email=human.email,
            )
        )

    def ticket(self, attendee: Attendees, product: Products, **fields) -> None:
        self._add(
            AttendeeProducts(
                tenant_id=self.tenant.id,
                attendee_id=attendee.id,
                product_id=product.id,
                check_in_code=uuid.uuid4().hex[:10].upper(),
                **{"product_category_snapshot": product.category, **fields},
            )
        )

    def application(
        self, popup: Popups, human: Humans, status: ApplicationStatus
    ) -> None:
        self._add(
            Applications(
                tenant_id=self.tenant.id,
                popup_id=popup.id,
                sales_flow_id=application_flow_id(self.db, popup.id),
                human_id=human.id,
                status=status.value,
            )
        )

    def event(self, *, starts: timedelta = timedelta(days=-5), **fields) -> Events:
        start = NOW + starts
        fields.setdefault("popup_id", self.popup().id)
        fields.setdefault("owner_id", uuid.uuid4())
        return self._add(
            Events(
                tenant_id=self.tenant.id,
                title="Event",
                start_time=start,
                end_time=start + timedelta(hours=1),
                timezone="UTC",
                status=EventStatus.PUBLISHED,
                **fields,
            )
        )

    def venue(self, popup: Popups) -> EventVenues:
        return self._add(
            EventVenues(
                tenant_id=self.tenant.id,
                popup_id=popup.id,
                owner_id=uuid.uuid4(),
                title="Venue",
            )
        )

    def close_venue(self, venue: EventVenues, start: datetime) -> None:
        self._add(
            VenueExceptions(
                tenant_id=self.tenant.id,
                venue_id=venue.id,
                start_datetime=start,
                end_datetime=start + timedelta(hours=1),
                is_closed=True,
            )
        )

    def rsvp(
        self,
        event: Events,
        human_id: uuid.UUID,
        occurrence_start: datetime | None = None,
    ) -> None:
        self._add(
            EventParticipants(
                tenant_id=self.tenant.id,
                event_id=event.id,
                profile_id=human_id,
                status=ParticipantStatus.REGISTERED,
                occurrence_start=occurrence_start,
            )
        )

    def stats(self, human: Humans):  # noqa: ANN201
        return humans_crud.get_profile_stats(self.db, human.id)

    def popups(self, human: Humans) -> dict[uuid.UUID, HumanProfileStatsPopup]:
        return {popup.popup_id: popup for popup in self.stats(human).popups}


@pytest.fixture()
def world(db: Session, tenant_a: Tenants) -> World:
    return World(db, tenant_a)


def test_gatherings_need_an_active_ticket_when_tickets_are_on_record(
    world: World,
) -> None:
    me, other = world.human(), world.human()
    popup = world.popup()
    full = world.product(popup, TicketDuration.FULL)
    world.ticket(world.attendee(popup, other), full)
    world.application(popup, me, ApplicationStatus.ACCEPTED)
    mine = world.attendee(popup, me)

    assert world.popups(me) == {}

    # Neither a revoked ticket nor something that is not a ticket gets them in.
    world.ticket(mine, full, revoked_at=NOW)
    world.ticket(mine, world.product(popup, TicketDuration.FULL, "parking"))
    assert world.popups(me) == {}

    world.ticket(mine, full)
    assert world.popups(me)[popup.id].total_days == 10


def test_ended_gathering_without_ticket_records_counts_accepted_people(
    world: World,
) -> None:
    accepted, rejected = world.human(), world.human()
    ended = world.popup(status=PopupStatus.draft)
    upcoming = world.popup(starts=10)
    for popup in (ended, upcoming):
        world.application(popup, accepted, ApplicationStatus.ACCEPTED)
        world.application(popup, rejected, ApplicationStatus.REJECTED)

    [popup] = world.stats(accepted).popups
    assert (popup.popup_id, popup.ended, popup.total_days) == (ended.id, True, 0)
    assert world.popups(rejected) == {}


def test_accepted_people_count_where_tickets_are_flagged_incomplete(
    world: World,
) -> None:
    holder, accepted, rejected = world.human(), world.human(), world.human()
    popup = world.popup(tickets_incomplete=True)
    upcoming = world.popup(starts=10, tickets_incomplete=True)
    world.ticket(
        world.attendee(popup, holder), world.product(popup, TicketDuration.WEEK)
    )
    for gathering in (popup, upcoming):
        world.application(gathering, holder, ApplicationStatus.ACCEPTED)
        world.application(gathering, accepted, ApplicationStatus.ACCEPTED)
        world.application(gathering, rejected, ApplicationStatus.REJECTED)

    # A ticket on record still says how long they stayed.
    assert {p.popup_id: p.total_days for p in world.stats(holder).popups} == {
        popup.id: 7
    }
    assert {p.popup_id: p.total_days for p in world.stats(accepted).popups} == {
        popup.id: 0
    }
    assert world.popups(rejected) == {}


def test_total_days_leave_out_gatherings_that_have_not_ended(world: World) -> None:
    me = world.human()
    past = world.popup()
    running = world.popup(starts=-3)
    future = world.popup(starts=10)
    closed_early = world.popup(starts=-3, status=PopupStatus.ended)
    popups = (past, running, future, closed_early)
    for popup in popups:
        world.ticket(
            world.attendee(popup, me), world.product(popup, TicketDuration.WEEK)
        )

    stats = world.stats(me)

    assert {popup.popup_id: popup.ended for popup in stats.popups} == {
        past.id: True,
        running.id: False,
        future.id: False,
        closed_early.id: True,
    }
    assert stats.total_days == 14


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        pytest.param(lambda new: [new("day"), new("day")], 2, id="day-passes-add-up"),
        pytest.param(lambda new: [new("week"), new("day")], 8, id="week-and-day"),
        pytest.param(lambda new: [new("week")] * 2, 7, id="same-week-twice"),
        pytest.param(lambda new: [new("week"), new("month")], 20, id="capped"),
        pytest.param(lambda new: [new("day"), new("full")], 20, id="full"),
    ],
)
def test_days_cover_every_ticket_once(
    world: World, build: Callable[..., list[Products]], expected: int
) -> None:
    me = world.human()
    popup = world.popup(starts=-40, days=20)
    attendee = world.attendee(popup, me)
    products = build(lambda duration: world.product(popup, TicketDuration(duration)))
    for product in products:
        world.ticket(attendee, product)

    assert world.popups(me)[popup.id].total_days == expected


def test_tickets_sold_when_durations_were_categories_count(world: World) -> None:
    me = world.human()
    popup = world.popup()
    world.ticket(
        world.attendee(popup, me),
        world.product(popup, TicketDuration.WEEK),
        product_category_snapshot="week",
    )

    assert world.stats(me).total_days == 7


@pytest.mark.parametrize(
    ("displayed", "is_host"),
    [
        ("Ana Pérez", True),
        ("  ana   PÉREZ ", True),
        ("Ana", True),
        ("Ana Pérez & friends", True),
        (None, False),
        ("The gathering team", False),
        ("Anabel Gómez", False),
    ],
)
def test_creator_hosts_events_displayed_under_their_name(
    world: World, displayed: str | None, is_host: bool
) -> None:
    creator, guest = world.human(), world.human("Guest", "Person")
    event = world.event(owner_id=creator.id, host_display_name=displayed)
    world.rsvp(event, creator.id)
    world.rsvp(event, guest.id)

    stats = world.stats(creator)
    assert stats.events_hosted == int(is_host)
    assert stats.hosted_attendees_count == int(is_host)
    # Hosting and attending the same date are mutually exclusive.
    assert stats.events_attended == int(not is_host)
    assert len(world.stats(guest).most_shared_attendees) == int(not is_host)


def test_chosen_host_takes_precedence_over_the_creator(world: World) -> None:
    creator, host = world.human(), world.human("Chosen", "Host")
    world.event(owner_id=creator.id, host_id=host.id, host_display_name="Ana Pérez")

    assert world.stats(creator).events_hosted == 0
    assert world.stats(host).events_hosted == 1


def test_hosted_events_count_ended_dates_like_attended_ones(world: World) -> None:
    host, guest = world.human("Host"), world.human("Guest")
    series = world.event(
        starts=timedelta(days=-5, hours=-2),
        popup_id=world.popup(starts=-10, days=20).id,
        host_id=host.id,
        rrule="FREQ=DAILY;COUNT=10",
    )
    first = series.start_time
    series.recurrence_exdates = [(first + timedelta(days=1)).isoformat()]
    world.db.add(series)
    world.db.commit()
    world.event(starts=timedelta(days=3), host_id=host.id)
    for day in (0, 2, 3, 8):
        world.rsvp(series, guest.id, first + timedelta(days=day))

    stats = world.stats(host)

    # Days 0 to 5 have ended, minus the removed one.
    assert stats.events_hosted == 5
    [person] = stats.most_active_attendees_of_hosted_events
    assert person.event_count == 3
    assert world.stats(guest).events_attended == 3


def test_hosted_series_stops_with_its_gathering_and_skips_closed_dates(
    world: World,
) -> None:
    host = world.human("Host")
    # Ended ten days ago after running for ten.
    popup = world.popup(starts=-20, days=10)
    venue = world.venue(popup)
    series = world.event(
        starts=timedelta(days=-15),
        popup_id=popup.id,
        venue_id=venue.id,
        host_id=host.id,
        rrule="FREQ=DAILY",
    )
    assert world.stats(host).events_hosted == 5

    world.close_venue(venue, series.start_time + timedelta(days=1))
    assert world.stats(host).events_hosted == 4


def test_rsvp_without_occurrence_matches_the_first_date(world: World) -> None:
    me, peer = world.human(), world.human("Peer")
    event = world.event()
    world.rsvp(event, me.id)
    world.rsvp(event, peer.id, event.start_time)

    stats = world.stats(me)

    assert stats.events_attended == 1
    [person] = stats.most_shared_attendees
    assert (person.human_id, person.event_count) == (peer.id, 1)


def test_rsvps_of_deleted_people_take_no_place_in_the_ranking(world: World) -> None:
    me = world.human()
    peers = [world.human(f"Peer {index}") for index in range(5)]
    events = [world.event(host_id=me.id) for _ in range(2)]
    shared = [world.event() for _ in range(2)]
    deleted = uuid.uuid4()
    for event in events + shared:
        world.rsvp(event, deleted)
    for event in shared:
        world.rsvp(event, me.id)
    for peer in peers:
        world.rsvp(events[0], peer.id)
        world.rsvp(shared[0], peer.id)

    stats = world.stats(me)

    expected = {peer.id for peer in peers}
    assert {p.human_id for p in stats.most_shared_attendees} == expected
    assert {
        p.human_id for p in stats.most_active_attendees_of_hosted_events
    } == expected
    assert stats.hosted_attendees_count == 5
