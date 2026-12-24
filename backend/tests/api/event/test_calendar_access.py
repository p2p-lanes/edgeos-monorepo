"""``Popups.calendar_access``: who can open a popup's event calendar.

Every surface answers the same way: lists, detail, ICS, participants, counts,
venues, tracks and the anonymous feeds. Managers keep their own events and
guests the ones they were invited to by name.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.event.models import EventInvitations, Events
from app.api.event.schemas import EventStatus, EventVisibility
from app.api.event_participant.models import EventParticipants
from app.api.event_participant.schemas import ParticipantRole, ParticipantStatus
from app.api.event_settings.models import EventSettings
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.popup.schemas import CalendarAccess, PopupStatus
from app.api.product.models import Products
from app.api.sales_flow.crud import sales_flows_crud
from app.api.tenant.models import Tenants
from app.api.track.models import Tracks
from app.core.security import create_access_token

PEOPLE = ("member", "accepted", "ticket", "revoked", "invited", "host")

# Who gets the whole calendar at each level.
FULL = {
    CalendarAccess.public: {*PEOPLE},
    CalendarAccess.signed_in: {*PEOPLE},
    CalendarAccess.accepted: {"accepted", "ticket"},
    CalendarAccess.ticket: {"ticket"},
    CalendarAccess.closed: set(),
}
PARTIAL = {"invited", "host"}


def _auth(human: Humans) -> dict[str, str]:
    token = create_access_token(subject=human.id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


class Seed:
    def __init__(
        self,
        db: Session,
        tenant: Tenants,
        access: CalendarAccess,
        status: PopupStatus = PopupStatus.active,
    ) -> None:
        self.tenant = tenant
        self.popup = Popups(
            name="Calendar access",
            slug=f"cal-access-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant.id,
            status=status,
            calendar_access=access,
        )
        db.add(self.popup)
        db.flush()
        popup_id = self.popup.id
        flow = sales_flows_crud.provision_default_flow(
            db, popup_id=popup_id, tenant_id=tenant.id, sale_type="application"
        )
        self.track = Tracks(tenant_id=tenant.id, popup_id=popup_id, name="Track")
        product = Products(
            tenant_id=tenant.id,
            popup_id=popup_id,
            name="Pass",
            slug=f"pass-{uuid.uuid4().hex[:8]}",
            price=0,
            category="ticket",
        )
        db.add_all(
            [
                self.track,
                product,
                EventSettings(
                    tenant_id=tenant.id,
                    popup_id=popup_id,
                    timezone="UTC",
                    events_require_approval=False,
                ),
            ]
        )
        self.people = {
            name: Humans(
                tenant_id=tenant.id,
                email=f"cal-{name}-{uuid.uuid4().hex[:8]}@test.com",
                first_name=name.title(),
                last_name="Cal",
            )
            for name in PEOPLE
        }
        db.add_all(self.people.values())
        db.flush()
        db.add(
            Applications(
                tenant_id=tenant.id,
                popup_id=popup_id,
                sales_flow_id=flow.id,
                human_id=self.people["accepted"].id,
                status=ApplicationStatus.ACCEPTED.value,
            )
        )
        for name in ("ticket", "revoked"):
            human = self.people[name]
            attendee = Attendees(
                tenant_id=tenant.id,
                popup_id=popup_id,
                human_id=human.id,
                name=name,
                email=human.email,
            )
            db.add(attendee)
            db.flush()
            db.add(
                AttendeeProducts(
                    tenant_id=tenant.id,
                    attendee_id=attendee.id,
                    product_id=product.id,
                    check_in_code=uuid.uuid4().hex[:8].upper(),
                    product_category_snapshot="ticket",
                    requires_check_in_snapshot=False,
                    revoked_at=datetime.now(UTC) if name == "revoked" else None,
                )
            )
        self.start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=3)
        self.open = self._event(db, "Open session")
        self.hosted = self._event(db, "Hosted", host_id=self.people["host"].id)
        self.invited = self._event(db, "Invited")
        db.add(
            EventInvitations(
                tenant_id=tenant.id,
                event_id=self.invited.id,
                human_id=self.people["invited"].id,
            )
        )
        db.add(
            EventParticipants(
                tenant_id=tenant.id,
                event_id=self.open.id,
                profile_id=self.people["revoked"].id,
                status=ParticipantStatus.REGISTERED,
                role=ParticipantRole.ATTENDEE,
            )
        )
        db.commit()

    def _event(self, db: Session, title: str, **extra) -> Events:
        event = Events(
            tenant_id=self.tenant.id,
            popup_id=self.popup.id,
            owner_id=uuid.uuid4(),
            title=title,
            start_time=self.start,
            end_time=self.start + timedelta(hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
            track_id=self.track.id,
            tags=["cal"],
            **extra,
        )
        db.add(event)
        db.flush()
        return event

    def own_event(self, name: str) -> Events:
        return self.hosted if name == "host" else self.invited

    def event_reads(self, event: Events) -> list[str]:
        return [
            f"/api/v1/events/portal/events/{event.id}",
            f"/api/v1/events/portal/events/{event.id}/ics",
            f"/api/v1/event-participants/portal/participants?event_id={event.id}",
        ]

    def popup_reads(self) -> list[str]:
        popup = self.popup.id
        return [
            f"/api/v1/events/portal/popup-tags/{popup}",
            f"/api/v1/events/portal/events/track-counts?popup_id={popup}",
            f"/api/v1/events/portal/events/venue-counts?popup_id={popup}",
            f"/api/v1/event-venues/portal/venues?popup_id={popup}",
            f"/api/v1/tracks/portal/tracks?popup_id={popup}",
            f"/api/v1/tracks/portal/tracks/{self.track.id}",
            f"/api/v1/tracks/portal/tracks/{self.track.id}/events",
        ]


LEVELS = list(CalendarAccess)


@pytest.mark.parametrize("access", LEVELS)
def test_each_person_sees_what_the_level_gives_them(
    client: TestClient, db: Session, tenant_a: Tenants, access: CalendarAccess
) -> None:
    seed = Seed(db, tenant_a, access)
    popup_id = seed.popup.id
    everything = {"Open session", "Hosted", "Invited"}
    for name, human in seed.people.items():
        auth = _auth(human)
        full = name in FULL[access]
        partial = not full and name in PARTIAL
        if full:
            expected = everything
        elif partial:
            expected = {seed.own_event(name).title}
        else:
            expected = set()

        for query in (f"?popup_id={popup_id}", ""):
            listed = client.get(f"/api/v1/events/portal/events{query}", headers=auth)
            assert listed.status_code == 200, listed.text
            titles = {
                e["title"]
                for e in listed.json()["results"]
                if e["popup_id"] == str(popup_id)
            }
            assert titles == expected, (name, query)

        summary = client.get(
            f"/api/v1/events/portal/events/calendar-summary?popup_id={popup_id}",
            headers=auth,
        ).json()
        assert sum(day["count"] for day in summary) == len(expected), name

        for event in (seed.open, seed.hosted, seed.invited):
            status = 200 if event.title in expected else 404
            for url in seed.event_reads(event):
                assert client.get(url, headers=auth).status_code == status, (name, url)

        for url in seed.popup_reads():
            resp = client.get(url, headers=auth)
            assert resp.status_code == (200 if full or partial else 404), (name, url)

        portal = client.get(
            f"/api/v1/popups/portal/{seed.popup.slug}", headers=auth
        ).json()
        assert portal["events_enabled"] is (full or partial), name
        assert portal["calendar_access"] == access.value


@pytest.mark.parametrize("access", LEVELS)
def test_partial_view_gets_no_popup_wide_numbers(
    client: TestClient, db: Session, tenant_a: Tenants, access: CalendarAccess
) -> None:
    seed = Seed(db, tenant_a, access)
    auth = _auth(seed.people["host"])
    full = "host" in FULL[access]
    tags = client.get(
        f"/api/v1/events/portal/popup-tags/{seed.popup.id}", headers=auth
    ).json()
    assert tags == (["cal"] if full else [])
    counts = client.get(
        f"/api/v1/events/portal/events/track-counts?popup_id={seed.popup.id}",
        headers=auth,
    ).json()
    assert len(counts) == (1 if full else 0)
    track = client.get(
        f"/api/v1/tracks/portal/tracks/{seed.track.id}/events", headers=auth
    ).json()
    assert {e["title"] for e in track["results"]} == (
        {"Open session", "Hosted", "Invited"} if full else {"Hosted"}
    )


@pytest.mark.parametrize("status", [PopupStatus.active, PopupStatus.ended])
@pytest.mark.parametrize("access", LEVELS)
def test_only_a_public_calendar_answers_without_login(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    access: CalendarAccess,
    status: PopupStatus,
) -> None:
    seed = Seed(db, tenant_a, access, status)
    headers = {"X-Tenant-Id": str(tenant_a.id)}
    expected = 200 if access == CalendarAccess.public else 404
    assert (
        client.get(
            f"/api/v1/events/public/calendar?popup_slug={seed.popup.slug}",
            headers=headers,
        ).status_code
        == expected
    )
    assert (
        client.get(
            f"/api/v1/events/public/events/{seed.open.id}/share", headers=headers
        ).status_code
        == expected
    )
    if status == PopupStatus.active:
        assert (
            client.get(
                f"/api/v1/events/public/calendar.ics?popup_id={seed.popup.id}"
            ).status_code
            == expected
        )
        # The list stops at 100 popups, latest start first, and the test
        # tenant can hold more than that.
        seed.popup.start_date = date(2999, 1, 1)
        db.commit()
        listed = client.get("/api/v1/popups/public/list", headers=headers).json()
        mine = next(p for p in listed if p["id"] == str(seed.popup.id))
        assert mine["events_enabled"] is (access == CalendarAccess.public)


@pytest.mark.parametrize("access", LEVELS)
def test_a_draft_popup_stays_closed_whatever_the_level(
    client: TestClient, db: Session, tenant_a: Tenants, access: CalendarAccess
) -> None:
    seed = Seed(db, tenant_a, access, PopupStatus.draft)
    for name in ("member", "accepted", "ticket", "invited"):
        auth = _auth(seed.people[name])
        for url in [*seed.event_reads(seed.invited), *seed.popup_reads()]:
            assert client.get(url, headers=auth).status_code == 404, (name, url)


@pytest.mark.parametrize("access", LEVELS)
def test_signing_up_and_creating_follow_the_calendar(
    client: TestClient, db: Session, tenant_a: Tenants, access: CalendarAccess
) -> None:
    seed = Seed(db, tenant_a, access)
    holder = seed.people["ticket"]
    full = "ticket" in FULL[access]
    rsvp = client.post(
        f"/api/v1/event-participants/portal/register/{seed.open.id}",
        headers=_auth(holder),
    )
    assert rsvp.status_code == (200 if full else 404), rsvp.text

    def create(name: str) -> int:
        return client.post(
            "/api/v1/events/portal/events",
            headers=_auth(seed.people[name]),
            json={
                "popup_id": str(seed.popup.id),
                "title": "New",
                "start_time": seed.start.isoformat(),
                "end_time": (seed.start + timedelta(hours=1)).isoformat(),
                "custom_location_name": "Garden",
                "custom_location_url": "https://example.com/garden",
                "status": "published",
            },
        ).status_code

    assert create("ticket") == (201 if full else 404)
    assert create("host") == (201 if "host" in FULL[access] else 403)
    settings = client.get(
        f"/api/v1/event-settings/portal/settings/{seed.popup.id}",
        headers=_auth(seed.people["host"]),
    ).json()
    assert settings["event_enabled"] is ("host" in FULL[access])


def test_a_closed_calendar_keeps_hosts_and_sign_ups_working(
    client: TestClient, db: Session, tenant_a: Tenants
) -> None:
    seed = Seed(db, tenant_a, CalendarAccess.closed)
    with patch("app.api.event.router._send_event_itip", new=AsyncMock()):
        edited = client.patch(
            f"/api/v1/events/portal/events/{seed.hosted.id}",
            headers=_auth(seed.people["host"]),
            json={"title": "Hosted, renamed"},
        )
        assert edited.status_code == 200, edited.text
        # Leaving an event must stay possible after the calendar closes.
        left = client.post(
            f"/api/v1/event-participants/portal/cancel-registration/{seed.open.id}",
            headers=_auth(seed.people["revoked"]),
        )
    assert left.status_code == 200, left.text


def test_a_private_event_still_needs_its_own_invitation(
    client: TestClient, db: Session, tenant_a: Tenants
) -> None:
    seed = Seed(db, tenant_a, CalendarAccess.ticket)
    seed.open.visibility = EventVisibility.PRIVATE
    db.add(seed.open)
    db.commit()
    auth = _auth(seed.people["ticket"])
    for url in seed.event_reads(seed.open):
        assert client.get(url, headers=auth).status_code == 404
    rsvp = client.post(
        f"/api/v1/event-participants/portal/register/{seed.open.id}", headers=auth
    )
    assert rsvp.status_code == 404


@pytest.mark.parametrize("access", LEVELS)
def test_the_backoffice_is_not_affected(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_token_tenant_a: str,
    access: CalendarAccess,
) -> None:
    seed = Seed(db, tenant_a, access)
    headers = {"Authorization": f"Bearer {admin_token_tenant_a}"}
    listed = client.get(f"/api/v1/events?popup_id={seed.popup.id}", headers=headers)
    assert len(listed.json()["results"]) == 3
    popup = client.patch(
        f"/api/v1/popups/{seed.popup.id}",
        headers=headers,
        json={"calendar_access": "ticket"},
    )
    assert popup.status_code == 200, popup.text
    assert popup.json()["calendar_access"] == "ticket"
    rejected = client.patch(
        f"/api/v1/popups/{seed.popup.id}",
        headers=headers,
        json={"calendar_access": "friends"},
    )
    assert rejected.status_code == 422
