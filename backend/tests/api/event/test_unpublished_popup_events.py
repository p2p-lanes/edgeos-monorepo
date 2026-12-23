"""Events of a draft or archived popup stay out of reach from the portal.

A popup can hold events before it is published, or keep past ones while it is
hidden. Only the people who manage an event may read it there, and nobody may
change it. The backoffice is unaffected.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.event.models import Events
from app.api.event.schemas import EventStatus, EventVisibility
from app.api.event_participant.models import EventParticipants
from app.api.event_participant.schemas import ParticipantRole, ParticipantStatus
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.tenant.models import Tenants
from app.api.track.models import Tracks
from app.core.security import create_access_token

UNPUBLISHED = [PopupStatus.draft, PopupStatus.archived]


def _auth(human: Humans) -> dict[str, str]:
    token = create_access_token(subject=human.id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


def _human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"unpublished-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Una",
        last_name="Pub",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


class Seed:
    def __init__(self, db: Session, tenant: Tenants, status: PopupStatus) -> None:
        self.popup = Popups(
            name="Unpublished",
            slug=f"unpublished-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant.id,
            status=status,
        )
        db.add(self.popup)
        db.flush()
        self.track = Tracks(
            tenant_id=tenant.id, popup_id=self.popup.id, name="Main track"
        )
        db.add(self.track)
        db.commit()
        self.owner = _human(db, tenant)
        self.outsider = _human(db, tenant)
        self.guest = _human(db, tenant)
        start = datetime.now(UTC) + timedelta(days=3)
        self.event = Events(
            tenant_id=tenant.id,
            popup_id=self.popup.id,
            owner_id=self.owner.id,
            title="Quiet session",
            start_time=start,
            end_time=start + timedelta(hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
            track_id=self.track.id,
            tags=["quiet"],
        )
        db.add(self.event)
        db.flush()
        db.add(
            EventParticipants(
                tenant_id=tenant.id,
                event_id=self.event.id,
                profile_id=self.guest.id,
                status=ParticipantStatus.REGISTERED,
                role=ParticipantRole.ATTENDEE,
            )
        )
        db.commit()
        db.refresh(self.event)

    def reads(self) -> dict[str, str]:
        popup, event = self.popup.id, self.event.id
        return {
            "list": f"/api/v1/events/portal/events?popup_id={popup}",
            "summary": f"/api/v1/events/portal/events/calendar-summary?popup_id={popup}",
            "detail": f"/api/v1/events/portal/events/{event}",
            "ics": f"/api/v1/events/portal/events/{event}/ics",
            "participants": f"/api/v1/event-participants/portal/participants?event_id={event}",
            "tags": f"/api/v1/events/portal/popup-tags/{popup}",
            "track counts": f"/api/v1/events/portal/events/track-counts?popup_id={popup}",
            "venue counts": f"/api/v1/events/portal/events/venue-counts?popup_id={popup}",
            "track": f"/api/v1/tracks/portal/tracks/{self.track.id}/events",
        }


def _share(client: TestClient, seed: Seed, tenant: Tenants) -> int:
    return client.get(
        f"/api/v1/events/public/events/{seed.event.id}/share",
        headers={"X-Tenant-Id": str(tenant.id)},
    ).status_code


@pytest.mark.parametrize("status", UNPUBLISHED)
def test_others_cannot_read_the_events(
    client: TestClient, db: Session, tenant_a: Tenants, status: PopupStatus
) -> None:
    seed = Seed(db, tenant_a, status)
    for person in (seed.outsider, seed.guest):
        for name, url in seed.reads().items():
            resp = client.get(url, headers=_auth(person))
            if name == "list":
                assert resp.json()["results"] == []
            elif name == "summary":
                assert resp.json() == []
            else:
                assert resp.status_code == 404, (name, resp.text)
    # Without a popup filter the list spans popups: this one stays out too.
    everything = client.get(
        "/api/v1/events/portal/events?search=Quiet session",
        headers=_auth(seed.outsider),
    )
    ids = {row["id"] for row in everything.json()["results"]}
    assert str(seed.event.id) not in ids
    assert _share(client, seed, tenant_a) == 404


def test_an_active_popup_still_shows_them(
    client: TestClient, db: Session, tenant_a: Tenants
) -> None:
    seed = Seed(db, tenant_a, PopupStatus.active)
    for name, url in seed.reads().items():
        resp = client.get(url, headers=_auth(seed.outsider))
        assert resp.status_code == 200, (name, resp.text)
    listed = client.get(seed.reads()["list"], headers=_auth(seed.outsider)).json()
    assert [row["id"] for row in listed["results"]] == [str(seed.event.id)]
    assert _share(client, seed, tenant_a) == 200


@pytest.mark.parametrize("status", UNPUBLISHED)
def test_a_manager_reads_but_cannot_change_or_contact(
    client: TestClient, db: Session, tenant_a: Tenants, status: PopupStatus
) -> None:
    seed = Seed(db, tenant_a, status)
    auth, event = _auth(seed.owner), seed.event.id
    listed = client.get(seed.reads()["list"], headers=auth).json()
    assert [row["id"] for row in listed["results"]] == [str(event)]
    assert client.get(seed.reads()["detail"], headers=auth).status_code == 200

    emails = client.get(
        f"/api/v1/event-participants/portal/attendee-emails?event_id={event}",
        headers=auth,
    )
    assert emails.status_code == 404

    send = AsyncMock(return_value=None)
    with patch("app.services.event_itip.send_event_itip", new=send):
        base = f"/api/v1/events/portal/events/{event}"
        attempts = [
            client.patch(base, headers=auth, json={"title": "Renamed"}),
            client.post(f"{base}/cancel", headers=auth),
            client.delete(base, headers=auth),
            client.post(
                f"/api/v1/event-messages/portal/events/{event}",
                headers=auth,
                json={"id": str(uuid.uuid4()), "body": "Hello"},
            ),
        ]
    assert [resp.status_code for resp in attempts] == [403] * 4
    assert send.await_count == 0
    db.refresh(seed.event)
    assert seed.event.title == "Quiet session"


@pytest.mark.parametrize("status", UNPUBLISHED)
def test_nobody_can_rsvp_cancel_or_create(
    client: TestClient, db: Session, tenant_a: Tenants, status: PopupStatus
) -> None:
    seed = Seed(db, tenant_a, status)
    base = "/api/v1/event-participants/portal"
    register = client.post(
        f"{base}/register/{seed.event.id}", headers=_auth(seed.outsider), json={}
    )
    cancel = client.post(
        f"{base}/cancel-registration/{seed.event.id}",
        headers=_auth(seed.guest),
        json={},
    )
    start = datetime.now(UTC) + timedelta(days=4)
    create = client.post(
        "/api/v1/events/portal/events",
        headers=_auth(seed.outsider),
        json={
            "popup_id": str(seed.popup.id),
            "title": "New",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=1)).isoformat(),
            "custom_location_name": "Garden",
            "custom_location_url": "https://example.com/garden",
        },
    )
    assert [r.status_code for r in (register, cancel, create)] == [403] * 3


def test_the_backoffice_still_reads_and_edits(
    client: TestClient, db: Session, tenant_a: Tenants, admin_token_tenant_a: str
) -> None:
    seed = Seed(db, tenant_a, PopupStatus.draft)
    auth = {"Authorization": f"Bearer {admin_token_tenant_a}"}
    listed = client.get(f"/api/v1/events?popup_id={seed.popup.id}", headers=auth)
    assert [row["id"] for row in listed.json()["results"]] == [str(seed.event.id)]
    renamed = client.patch(
        f"/api/v1/events/{seed.event.id}", headers=auth, json={"tags": ["edited"]}
    )
    assert renamed.status_code == 200, renamed.text
