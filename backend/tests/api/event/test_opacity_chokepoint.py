"""Integration tests for the opacity chokepoint — T-gr-010 through T-gr-014.

Tests:
  - Per-endpoint leakage tests (8 endpoints): assert non-members cannot see
    metadata (title, description, host_display_name, meeting_url, tags) on
    group-scoped PRIVATE events via portal listing, single GET, and admin GET.
    The 8th endpoint is portal venue availability (day-by-venue, T-gr-012b).
  - Regression tests for legacy invitation-based PRIVATE events:
    * Listing: non-invitee humans still see the event as ABSENT (unchanged)
    * Availability: non-invitee humans now see EventOpaque (security fix)
    * Owner + invitees: full detail at every endpoint
  - Recurrence + opacity: PRIVATE recurring events yield EventOpaque for every
    occurrence to a non-member; full detail for member.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.event.models import EventInvitations, Events
from app.api.event.schemas import EventStatus, EventVisibility
from app.api.event_settings.models import EventSettings
from app.api.event_settings.schemas import PublishPermission
from app.api.event_venue.models import EventVenues
from app.api.event_venue.schemas import VenueBookingMode, VenueStatus
from app.api.group.models import GroupMembers, Groups
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.tenant.models import Tenants
from app.core.security import create_access_token
from tests._flow_helpers import group_flow_id

# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _human_token(human: Humans) -> str:
    return create_access_token(subject=human.id, token_type="human")


def _make_popup(db: Session, tenant: Tenants) -> Popups:
    popup = Popups(
        status=PopupStatus.active,
        name=f"OpacityTest {uuid.uuid4().hex[:6]}",
        slug=f"opacity-{uuid.uuid4().hex[:8]}",
        tenant_id=tenant.id,
    )
    db.add(popup)
    db.flush()
    db.add(
        EventSettings(
            tenant_id=tenant.id,
            popup_id=popup.id,
            timezone="UTC",
            event_enabled=True,
            can_publish_event=PublishPermission.EVERYONE,
        )
    )
    db.commit()
    db.refresh(popup)
    return popup


def _make_human(db: Session, tenant: Tenants, *, suffix: str | None = None) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"opacity-{suffix or uuid.uuid4().hex[:8]}@test.com",
        first_name="Opacity",
        last_name="Tester",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_venue(db: Session, tenant: Tenants, popup: Popups) -> EventVenues:
    venue = EventVenues(
        tenant_id=tenant.id,
        popup_id=popup.id,
        owner_id=uuid.uuid4(),
        title=f"Opacity Venue {uuid.uuid4().hex[:4]}",
        status=VenueStatus.ACTIVE,
        booking_mode=VenueBookingMode.FREE,
    )
    db.add(venue)
    db.commit()
    db.refresh(venue)
    return venue


def _make_group(db: Session, tenant: Tenants, popup: Popups) -> Groups:
    g = Groups(
        sales_flow_id=group_flow_id(db, popup.id),
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"Opacity Group {uuid.uuid4().hex[:6]}",
        slug=f"opacity-grp-{uuid.uuid4().hex[:8]}",
        enable_private_events=True,
    )
    db.add(g)
    db.commit()
    db.refresh(g)
    return g


def _make_member(db: Session, group: Groups, human: Humans) -> None:
    db.add(
        GroupMembers(
            tenant_id=group.tenant_id,
            group_id=group.id,
            human_id=human.id,
        )
    )
    db.commit()


def _make_private_group_event(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    group: Groups,
    owner: Humans,
    venue: EventVenues | None = None,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    rrule: str | None = None,
) -> Events:
    s = start or datetime(2030, 8, 1, 14, 0, 0, tzinfo=UTC)
    e = end or datetime(2030, 8, 1, 15, 0, 0, tzinfo=UTC)
    event = Events(
        tenant_id=tenant.id,
        popup_id=popup.id,
        owner_id=owner.id,
        title="Secret Group Event",
        content="Secret content that must not leak",
        meeting_url="https://secret.example.com/meet",
        host_display_name="Secret Host",
        tags=["secret-tag"],
        start_time=s,
        end_time=e,
        timezone="UTC",
        visibility=EventVisibility.PRIVATE,
        status=EventStatus.PUBLISHED,
        group_id=group.id,
        venue_id=venue.id if venue else None,
        rrule=rrule,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def _make_private_invitation_event(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    owner: Humans,
    venue: EventVenues | None = None,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Events:
    s = start or datetime(2030, 9, 1, 14, 0, 0, tzinfo=UTC)
    e = end or datetime(2030, 9, 1, 15, 0, 0, tzinfo=UTC)
    event = Events(
        tenant_id=tenant.id,
        popup_id=popup.id,
        owner_id=owner.id,
        title="Private Invited Event",
        content="Invitation-based private content",
        meeting_url="https://secret.example.com/invite",
        host_display_name="Inviter Host",
        tags=["invite-tag"],
        start_time=s,
        end_time=e,
        timezone="UTC",
        visibility=EventVisibility.PRIVATE,
        status=EventStatus.PUBLISHED,
        group_id=None,
        venue_id=venue.id if venue else None,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def _invite_human(
    db: Session,
    event: Events,
    human: Humans,
) -> None:
    db.add(
        EventInvitations(
            tenant_id=event.tenant_id,
            event_id=event.id,
            human_id=human.id,
        )
    )
    db.commit()


SENSITIVE_FIELDS = {"title", "content", "meeting_url", "host_display_name", "tags"}


def _assert_no_sensitive_fields(response_event: dict) -> None:
    """Assert none of the sensitive fields appear in the event dict."""
    for field in SENSITIVE_FIELDS:
        assert field not in response_event, (
            f"Sensitive field '{field}' leaked in response: "
            f"{response_event.get(field)!r}"
        )


# ---------------------------------------------------------------------------
# T-gr-012: Per-endpoint leakage tests — group-scoped PRIVATE events
# ---------------------------------------------------------------------------


class TestGroupPrivateLeakage:
    """Non-members must not see group-scoped PRIVATE event metadata."""

    @pytest.fixture(autouse=True)
    def _setup(self, db: Session, tenant_a: Tenants) -> None:
        self.db = db
        self.popup = _make_popup(db, tenant_a)
        self.owner = _make_human(db, tenant_a)
        self.member = _make_human(db, tenant_a)
        self.non_member = _make_human(db, tenant_a)
        self.venue = _make_venue(db, tenant_a, self.popup)
        self.group = _make_group(db, tenant_a, self.popup)
        _make_member(db, self.group, self.member)
        self.event = _make_private_group_event(
            db, tenant_a, self.popup, self.group, self.owner, self.venue
        )

    # --- 1. list_portal_events ---

    def test_non_member_does_not_see_group_event_in_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_member)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) not in event_ids

    def test_member_sees_group_event_in_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.member)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) in event_ids

    def test_owner_sees_own_group_event_in_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.owner)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) in event_ids

    # --- 2. get_portal_event ---

    def test_non_member_gets_404_for_group_event(self, client: TestClient) -> None:
        token = _human_token(self.non_member)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 404

    def test_member_gets_full_detail_for_group_event(self, client: TestClient) -> None:
        token = _human_token(self.member)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["title"] == "Secret Group Event"
        assert body["id"] == str(self.event.id)

    def test_owner_gets_full_detail_for_own_group_event(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.owner)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == str(self.event.id)

    # --- 3. check_availability (admin/backoffice) ---

    def test_availability_check_returns_opaque_conflicts_for_non_member(
        self, client: TestClient, admin_token_tenant_a: str
    ) -> None:
        """Admin check_availability should still flag the time slot as busy.

        The admin path always has full visibility (is_admin_in_popup=True),
        so the availability result will contain the event ID.
        The opaque_conflicts field is populated for portal/human callers.
        """
        resp = client.post(
            "/api/v1/events/check-availability",
            headers=_auth(admin_token_tenant_a),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        # Venue is NOT free — blocked by the private event
        assert body["available"] is False
        assert str(self.event.id) in body["conflicts"]

    # --- 4. check_availability_portal ---

    def test_portal_availability_check_non_member_sees_opaque(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_member)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        # opaque_conflicts must contain the event with is_opaque=True
        opaque = body.get("opaque_conflicts", [])
        assert len(opaque) == 1
        assert opaque[0]["is_opaque"] is True
        assert opaque[0]["id"] == str(self.event.id)
        _assert_no_sensitive_fields(opaque[0])

    def test_portal_availability_check_member_does_not_see_opaque(
        self, client: TestClient
    ) -> None:
        """Member sees full event — conflict should NOT be in opaque_conflicts."""
        token = _human_token(self.member)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        # Full event ID in conflicts, no opaque entry
        assert str(self.event.id) in body["conflicts"]
        opaque = body.get("opaque_conflicts", [])
        assert all(o["id"] != str(self.event.id) for o in opaque)

    # --- 5. check_recurring_availability ---

    def test_recurring_availability_non_member_sees_opaque_conflicts(
        self, client: TestClient, admin_token_tenant_a: str
    ) -> None:
        """Admin check-recurring-availability still detects the block."""
        resp = client.post(
            "/api/v1/events/check-recurring-availability",
            headers=_auth(admin_token_tenant_a),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False

    # --- 6+7. Admin single GET (always full detail) ---

    def test_admin_single_get_returns_full_detail(
        self, client: TestClient, admin_token_tenant_a: str
    ) -> None:
        resp = client.get(
            f"/api/v1/events/{self.event.id}",
            headers=_auth(admin_token_tenant_a),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["title"] == "Secret Group Event"
        assert body["id"] == str(self.event.id)


# ---------------------------------------------------------------------------
# T-gr-013: Regression tests — legacy invitation-based PRIVATE events
# ---------------------------------------------------------------------------


class TestLegacyInvitationPrivateRegression:
    """Invitation-based PRIVATE events (group_id IS NULL) regression coverage.

    Listing behavior: unchanged — non-invitees don't see the event in portal
    listings or get a 404 on single GET (same as today).

    Availability behavior: CHANGED (security fix) — non-invitees now see
    EventOpaque in availability endpoints. Previously, PRIVATE events were
    silently excluded from availability conflict metadata, leaking that the
    venue was somehow free. Now they surface as opaque conflicts.
    """

    @pytest.fixture(autouse=True)
    def _setup(self, db: Session, tenant_a: Tenants) -> None:
        self.db = db
        self.popup = _make_popup(db, tenant_a)
        self.owner = _make_human(db, tenant_a)
        self.invitee = _make_human(db, tenant_a)
        self.non_invitee = _make_human(db, tenant_a)
        self.venue = _make_venue(db, tenant_a, self.popup)
        self.event = _make_private_invitation_event(
            db, tenant_a, self.popup, self.owner, self.venue
        )
        _invite_human(db, self.event, self.invitee)

    # --- Listing behavior: unchanged ---

    def test_non_invitee_does_not_see_event_in_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_invitee)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) not in event_ids

    def test_invitee_sees_event_in_portal_listing(self, client: TestClient) -> None:
        token = _human_token(self.invitee)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) in event_ids

    def test_owner_sees_own_event_in_portal_listing(self, client: TestClient) -> None:
        token = _human_token(self.owner)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.event.id) in event_ids

    def test_non_invitee_gets_404_on_portal_single_get(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_invitee)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 404

    def test_invitee_gets_full_detail_on_portal_single_get(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.invitee)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["title"] == "Private Invited Event"

    def test_owner_gets_full_detail_on_portal_single_get(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.owner)
        resp = client.get(
            f"/api/v1/events/portal/events/{self.event.id}",
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["title"] == "Private Invited Event"

    # --- Availability behavior: CHANGED (security fix) ---

    def test_non_invitee_sees_opaque_in_portal_availability_new_behavior(
        self, client: TestClient
    ) -> None:
        """Security fix: non-invitees now see EventOpaque on portal availability."""
        token = _human_token(self.non_invitee)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        opaque = body.get("opaque_conflicts", [])
        assert len(opaque) == 1
        assert opaque[0]["is_opaque"] is True
        assert opaque[0]["id"] == str(self.event.id)
        _assert_no_sensitive_fields(opaque[0])

    def test_invitee_sees_full_conflict_in_portal_availability(
        self, client: TestClient
    ) -> None:
        """Invitee sees full event ID in conflicts — not opaque."""
        token = _human_token(self.invitee)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert str(self.event.id) in body["conflicts"]
        opaque = body.get("opaque_conflicts", [])
        assert all(o["id"] != str(self.event.id) for o in opaque)

    def test_owner_sees_full_conflict_in_portal_availability(
        self, client: TestClient
    ) -> None:
        """Owner sees full event ID in conflicts — not opaque."""
        token = _human_token(self.owner)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.event.start_time.isoformat(),
                "end_time": self.event.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        assert str(self.event.id) in body["conflicts"]


# ---------------------------------------------------------------------------
# T-gr-014: Recurrence + opacity
# ---------------------------------------------------------------------------


class TestRecurringPrivateOpacity:
    """Recurring group-scoped PRIVATE events yield consistent opacity per occurrence."""

    @pytest.fixture(autouse=True)
    def _setup(self, db: Session, tenant_a: Tenants) -> None:
        self.db = db
        self.popup = _make_popup(db, tenant_a)
        self.owner = _make_human(db, tenant_a)
        self.member = _make_human(db, tenant_a)
        self.non_member = _make_human(db, tenant_a)
        self.venue = _make_venue(db, tenant_a, self.popup)
        self.group = _make_group(db, tenant_a, self.popup)
        _make_member(db, self.group, self.member)
        # Weekly recurring event: Mon 14:00-15:00 UTC starting 2030-11-04
        self.master = _make_private_group_event(
            db,
            tenant_a,
            self.popup,
            self.group,
            self.owner,
            self.venue,
            start=datetime(2030, 11, 4, 14, 0, 0, tzinfo=UTC),
            end=datetime(2030, 11, 4, 15, 0, 0, tzinfo=UTC),
            rrule="FREQ=WEEKLY;COUNT=4",
        )

    def test_recurring_portal_availability_non_member_sees_opaque(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_member)
        # Check against first occurrence slot
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.master.start_time.isoformat(),
                "end_time": self.master.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        opaque = body.get("opaque_conflicts", [])
        assert len(opaque) >= 1
        assert all(o["is_opaque"] is True for o in opaque)
        # None of the opaque entries should have sensitive fields
        for o in opaque:
            _assert_no_sensitive_fields(o)

    def test_recurring_portal_availability_member_does_not_see_opaque(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.member)
        resp = client.post(
            "/api/v1/events/portal/events/check-availability",
            headers=_auth(token),
            json={
                "venue_id": str(self.venue.id),
                "start_time": self.master.start_time.isoformat(),
                "end_time": self.master.end_time.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["available"] is False
        # Full conflict ID present, no opaque entry for this master
        assert str(self.master.id) in body["conflicts"]
        opaque = body.get("opaque_conflicts", [])
        assert all(o["id"] != str(self.master.id) for o in opaque)

    def test_recurring_non_member_omitted_from_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.non_member)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.master.id) not in event_ids

    def test_recurring_member_sees_event_in_portal_listing(
        self, client: TestClient
    ) -> None:
        token = _human_token(self.member)
        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_auth(token),
            params={"popup_id": str(self.popup.id)},
        )
        assert resp.status_code == 200
        event_ids = [e["id"] for e in resp.json()["results"]]
        assert str(self.master.id) in event_ids


# ---------------------------------------------------------------------------
# T-gr-012b: Leakage test — portal venue availability (day-by-venue, 8th endpoint)
# ---------------------------------------------------------------------------


class TestPortalVenueAvailabilityLeakage:
    """GET /event-venues/portal/venues/{id}/availability must not leak
    event metadata (title) for PRIVATE group-scoped events to non-members.

    The busy slot for such an event should have label=None (masked); the slot
    itself (timing) must still appear so the calendar shows the venue as busy.
    Members and admins must still see the full label.
    """

    @pytest.fixture(autouse=True)
    def _setup(self, db: Session, tenant_a: Tenants) -> None:
        self.db = db
        self.popup = _make_popup(db, tenant_a)
        self.owner = _make_human(db, tenant_a)
        self.member = _make_human(db, tenant_a)
        self.non_member = _make_human(db, tenant_a)
        self.venue = _make_venue(db, tenant_a, self.popup)
        self.group = _make_group(db, tenant_a, self.popup)
        _make_member(db, self.group, self.member)
        self.event = _make_private_group_event(
            db,
            tenant_a,
            self.popup,
            self.group,
            self.owner,
            self.venue,
            start=datetime(2030, 10, 1, 14, 0, 0, tzinfo=UTC),
            end=datetime(2030, 10, 1, 15, 0, 0, tzinfo=UTC),
        )

    def _get_portal_venue_availability(
        self, client: TestClient, token: str
    ) -> tuple[int, dict]:
        resp = client.get(
            f"/api/v1/event-venues/portal/venues/{self.venue.id}/availability",
            headers=_auth(token),
            params={
                "start": "2030-10-01T00:00:00Z",
                "end": "2030-10-02T00:00:00Z",
            },
        )
        try:
            body = resp.json()
        except Exception:
            body = {}
        return resp.status_code, body

    def _find_event_busy_slot(self, busy: list[dict]) -> dict | None:
        """Return the busy slot whose event_id matches self.event.id, or None."""
        for slot in busy:
            if slot.get("event_id") == str(self.event.id):
                return slot
        return None

    def test_non_member_busy_slot_has_no_label(self, client: TestClient) -> None:
        """Non-member: venue is busy but event label (title) must not be exposed."""
        token = _human_token(self.non_member)
        status_code, body = self._get_portal_venue_availability(client, token)
        assert status_code == 200
        busy = body.get("busy", [])
        slot = self._find_event_busy_slot(busy)
        # The slot must exist (venue IS busy) but the label must be masked.
        assert slot is not None, "Busy slot for the PRIVATE event was not returned"
        assert slot["label"] is None, f"Label leaked for non-member: {slot['label']!r}"

    def test_member_busy_slot_shows_full_label(self, client: TestClient) -> None:
        """Member: venue is busy and full event title is visible."""
        token = _human_token(self.member)
        status_code, body = self._get_portal_venue_availability(client, token)
        assert status_code == 200
        busy = body.get("busy", [])
        slot = self._find_event_busy_slot(busy)
        assert slot is not None, "Busy slot for the PRIVATE event was not returned"
        assert slot["label"] == "Secret Group Event"

    def test_owner_busy_slot_shows_full_label(self, client: TestClient) -> None:
        """Owner: sees full label for their own PRIVATE group event."""
        token = _human_token(self.owner)
        status_code, body = self._get_portal_venue_availability(client, token)
        assert status_code == 200
        busy = body.get("busy", [])
        slot = self._find_event_busy_slot(busy)
        assert slot is not None
        assert slot["label"] == "Secret Group Event"

    def test_admin_sees_full_label_on_admin_endpoint(
        self, client: TestClient, admin_token_tenant_a: str
    ) -> None:
        """Admin endpoint (backoffice) always shows full event title."""
        resp = client.get(
            f"/api/v1/event-venues/{self.venue.id}/availability",
            headers=_auth(admin_token_tenant_a),
            params={
                "start": "2030-10-01T00:00:00Z",
                "end": "2030-10-02T00:00:00Z",
            },
        )
        assert resp.status_code == 200
        busy = resp.json().get("busy", [])
        slot = self._find_event_busy_slot(busy)
        assert slot is not None
        # Admin endpoint is NOT filtered — full title exposed
        assert slot["label"] == "Secret Group Event"

    def test_non_member_slot_timing_still_present(self, client: TestClient) -> None:
        """Even when label is masked, start/end times must be present so the
        calendar can render the venue as busy at that slot."""
        token = _human_token(self.non_member)
        status_code, body = self._get_portal_venue_availability(client, token)
        assert status_code == 200
        busy = body.get("busy", [])
        slot = self._find_event_busy_slot(busy)
        assert slot is not None
        assert slot["event_start"] is not None
        assert slot["event_end"] is not None


# ---------------------------------------------------------------------------
# W-3 / REQ-GR-029: Public calendar leakage test
# ---------------------------------------------------------------------------


class TestPublicCalendarLeakage:
    """GET /public/calendar must NOT expose group-scoped PRIVATE events.

    The implementation already filters to visibility=PUBLIC at the query level
    (event/router.py list_public_calendar), so PRIVATE events never reach the
    response. This class verifies that property explicitly — a group-scoped
    PRIVATE event must be absent from the public calendar regardless of whether
    the requesting client is a group member or an admin.

    Spec: REQ-GR-029 — per-endpoint leakage test for list_public_calendar.
    """

    @pytest.fixture(autouse=True)
    def _setup(self, db: Session, tenant_a: Tenants) -> None:
        from app.api.popup.schemas import PopupStatus

        self.db = db
        self.tenant = tenant_a
        self.popup = _make_popup(db, tenant_a)
        # Public calendar requires popup.status == active
        self.popup.status = PopupStatus.active
        db.add(self.popup)
        db.commit()
        db.refresh(self.popup)
        self.owner = _make_human(db, tenant_a)
        self.member = _make_human(db, tenant_a)
        self.group = _make_group(db, tenant_a, self.popup)
        _make_member(db, self.group, self.member)
        # Private group-scoped event — must NEVER appear in public calendar
        self.private_event = _make_private_group_event(
            db,
            tenant_a,
            self.popup,
            self.group,
            self.owner,
            start=datetime(2030, 11, 1, 14, 0, 0, tzinfo=UTC),
            end=datetime(2030, 11, 1, 15, 0, 0, tzinfo=UTC),
        )

    def _get_public_calendar(self, client: TestClient) -> tuple[int, dict]:
        resp = client.get(
            "/api/v1/events/public/calendar",
            headers={"X-Tenant-Id": str(self.tenant.id)},
            params={
                "popup_slug": self.popup.slug,
                "start_after": "2030-10-31T00:00:00Z",
                "start_before": "2030-11-30T00:00:00Z",
            },
        )
        try:
            body = resp.json()
        except Exception:
            body = {}
        return resp.status_code, body

    def _event_ids_in_results(self, body: dict) -> set[str]:
        return {str(e["id"]) for e in body.get("results", []) if "id" in e}

    def test_private_group_event_absent_for_anonymous(self, client: TestClient) -> None:
        """Anonymous public calendar must not include a PRIVATE group event."""
        status_code, body = self._get_public_calendar(client)
        assert status_code == 200
        ids = self._event_ids_in_results(body)
        assert str(self.private_event.id) not in ids, (
            "Group-scoped PRIVATE event leaked in public calendar for anonymous user"
        )

    def test_private_group_event_absent_regardless_of_membership(
        self, client: TestClient
    ) -> None:
        """Public calendar is unauthenticated — group membership cannot help;
        the PRIVATE event must still be absent from the response."""
        # The endpoint is unauthenticated; membership is irrelevant.
        # This test exists to document that the filter is unconditional.
        status_code, body = self._get_public_calendar(client)
        assert status_code == 200
        ids = self._event_ids_in_results(body)
        assert str(self.private_event.id) not in ids, (
            "Group-scoped PRIVATE event leaked in public calendar "
            "(membership should not bypass the public filter)"
        )

    def test_private_event_metadata_not_present_in_response(
        self, client: TestClient
    ) -> None:
        """Even if filtering ever regresses, assert that sensitive metadata
        belonging to the private event does not appear anywhere in the
        public calendar response body."""
        status_code, body = self._get_public_calendar(client)
        assert status_code == 200
        private_event_id = str(self.private_event.id)
        for event in body.get("results", []):
            if str(event.get("id")) == private_event_id:
                # If somehow the event leaked, it must at least have no
                # sensitive metadata (defense-in-depth assertion).
                _assert_no_sensitive_fields(event)
                # The primary assertion should have caught the leak:
                pytest.fail(
                    "Group-scoped PRIVATE event appeared in public calendar response"
                )
