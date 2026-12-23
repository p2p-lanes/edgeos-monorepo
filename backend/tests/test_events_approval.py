"""Integration tests for the events approval flow.

Two distinct gates are covered:

Venue creation (portal → event-venues/portal/venues)
- ``humans_can_create_venues=False``  → 403 on portal POST.
- ``humans_can_create_venues=True`` + ``venues_require_approval=True``
  → venue lands in ``PENDING``.
- ``humans_can_create_venues=True`` + ``venues_require_approval=False``
  → venue lands in ``ACTIVE``.
- Portal venue listing hides ``PENDING`` rows.
- Admin PATCH to ``status=active`` moves a pending venue into the portal
  listing.

Event creation / approval (events/portal/events + /approve + /reject)
- ``event_enabled=False`` blocks portal creation.
- ``can_publish_event=admin_only`` blocks all portal creation (draft or
  published); only admins can create events via the backoffice.
- A venue with ``booking_mode=approval_required`` (or popup-level
  ``events_require_approval``) forces ``status=PENDING_APPROVAL`` while
  preserving the creator's chosen visibility; pending events are hidden from
  non-managers by the status gate, not by overwriting visibility.
- POST /events/{id}/approve promotes the event to PUBLISHED and keeps the
  creator's visibility unchanged.
- POST /events/{id}/reject marks the event as REJECTED.
- Both endpoints reject non-pending events with 400.

Email delivery in the approve/reject endpoints is controlled by
``settings.emails_enabled`` (False in the test env) so no mocking needed.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.event.models import Events
from app.api.event.schemas import EventStatus, EventVisibility
from app.api.event_settings.models import EventSettings
from app.api.event_settings.schemas import PublishPermission
from app.api.event_venue.models import EventVenues
from app.api.event_venue.schemas import VenueBookingMode, VenueStatus
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.tenant.models import Tenants
from app.core.security import create_access_token

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _human_auth(human: Humans) -> dict[str, str]:
    token = create_access_token(subject=human.id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


def _make_popup(db: Session, tenant: Tenants) -> Popups:
    popup = Popups(
        status=PopupStatus.active,
        name=f"Approval Test {uuid.uuid4().hex[:6]}",
        slug=f"approval-{uuid.uuid4().hex[:10]}",
        tenant_id=tenant.id,
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    return popup


def _set_event_settings(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    *,
    humans_can_create_venues: bool = False,
    venues_require_approval: bool = True,
    event_enabled: bool = True,
    can_publish_event: PublishPermission = PublishPermission.EVERYONE,
) -> EventSettings:
    """Upsert popup event settings (ensures a clean known state per test)."""
    existing = db.exec(
        select(EventSettings).where(EventSettings.popup_id == popup.id)
    ).first()
    if existing:
        db.delete(existing)
        db.commit()

    row = EventSettings(
        tenant_id=tenant.id,
        popup_id=popup.id,
        humans_can_create_venues=humans_can_create_venues,
        venues_require_approval=venues_require_approval,
        event_enabled=event_enabled,
        can_publish_event=can_publish_event,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _make_human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"approval-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Test",
        last_name="Human",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_venue(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    *,
    status: VenueStatus = VenueStatus.ACTIVE,
    booking_mode: VenueBookingMode = VenueBookingMode.FREE,
) -> EventVenues:
    venue = EventVenues(
        tenant_id=tenant.id,
        popup_id=popup.id,
        owner_id=uuid.uuid4(),
        title=f"Approval Venue {uuid.uuid4().hex[:4]}",
        status=status,
        booking_mode=booking_mode,
    )
    db.add(venue)
    db.commit()
    db.refresh(venue)
    return venue


def _venue_payload(popup: Popups, *, title: str | None = None) -> dict:
    return {
        "popup_id": str(popup.id),
        "title": title or f"Portal Venue {uuid.uuid4().hex[:4]}",
        "booking_mode": VenueBookingMode.FREE.value,
    }


def _event_payload(
    popup: Popups,
    *,
    venue_id: uuid.UUID | None = None,
    status: EventStatus = EventStatus.DRAFT,
    visibility: EventVisibility = EventVisibility.PUBLIC,
) -> dict:
    # Use a hard-coded future instant so the test doesn't race the clock.
    return {
        "popup_id": str(popup.id),
        "title": "Portal Approval Event",
        "start_time": "2026-05-05T14:00:00+00:00",
        "end_time": "2026-05-05T15:00:00+00:00",
        "timezone": "UTC",
        "visibility": visibility.value,
        "status": status.value,
        **({"venue_id": str(venue_id)} if venue_id else {}),
    }


# ---------------------------------------------------------------------------
# Venue approval flow
# ---------------------------------------------------------------------------


class TestVenueCreationGate:
    """POST /event-venues/portal/venues respects event settings."""

    def test_portal_create_blocked_when_feature_disabled(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup, humans_can_create_venues=False)
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/event-venues/portal/venues",
            headers=_human_auth(human),
            json=_venue_payload(popup),
        )

        assert resp.status_code == 403, resp.text

    def test_portal_create_when_approval_required_lands_in_pending(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(
            db,
            tenant_a,
            popup,
            humans_can_create_venues=True,
            venues_require_approval=True,
        )
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/event-venues/portal/venues",
            headers=_human_auth(human),
            json=_venue_payload(popup),
        )

        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == VenueStatus.PENDING.value

    def test_portal_create_without_approval_lands_active(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(
            db,
            tenant_a,
            popup,
            humans_can_create_venues=True,
            venues_require_approval=False,
        )
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/event-venues/portal/venues",
            headers=_human_auth(human),
            json=_venue_payload(popup),
        )

        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == VenueStatus.ACTIVE.value


class TestPortalVenueListHidesPending:
    """GET /event-venues/portal/venues filters out PENDING rows."""

    def test_pending_venue_hidden_then_appears_after_admin_activates(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        pending = _make_venue(db, tenant_a, popup, status=VenueStatus.PENDING)
        active = _make_venue(db, tenant_a, popup, status=VenueStatus.ACTIVE)

        first = client.get(
            "/api/v1/event-venues/portal/venues",
            headers=_human_auth(human),
            params={"popup_id": str(popup.id)},
        )
        assert first.status_code == 200, first.text
        visible_ids = {v["id"] for v in first.json()["results"]}
        assert str(active.id) in visible_ids
        assert str(pending.id) not in visible_ids

        patch = client.patch(
            f"/api/v1/event-venues/{pending.id}",
            headers=_auth(admin_token_tenant_a),
            json={"status": VenueStatus.ACTIVE.value},
        )
        assert patch.status_code == 200, patch.text

        second = client.get(
            "/api/v1/event-venues/portal/venues",
            headers=_human_auth(human),
            params={"popup_id": str(popup.id)},
        )
        assert second.status_code == 200, second.text
        assert str(pending.id) in {v["id"] for v in second.json()["results"]}


# ---------------------------------------------------------------------------
# Event approval flow
# ---------------------------------------------------------------------------


class TestEventCreationGate:
    """POST /events/portal/events respects event settings."""

    @pytest.mark.parametrize("approval", [None, True, False])
    @pytest.mark.parametrize("custom_location", [False, True])
    def test_approval_defaults_and_explicit_opt_out(
        self, client, db, tenant_a, approval, custom_location
    ):
        popup = _make_popup(db, tenant_a)
        if approval is not None:
            settings = _set_event_settings(db, tenant_a, popup)
            settings.events_require_approval = approval
            db.add(settings)
            db.commit()
        owner = _make_human(db, tenant_a)
        venue = None if custom_location else _make_venue(db, tenant_a, popup)
        payload = _event_payload(
            popup, venue_id=venue.id if venue else None, status=EventStatus.PUBLISHED
        )
        if custom_location:
            payload.update(
                custom_location_name="Community garden",
                custom_location_url="https://example.com/garden",
            )
        response = client.post(
            "/api/v1/events/portal/events", headers=_human_auth(owner), json=payload
        )
        assert response.status_code == 201, response.text
        assert response.json()["status"] == (
            "published" if approval is False else "pending_approval"
        )
        assert response.json()["visibility"] == "public"

    def test_portal_create_blocked_when_events_disabled(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup, event_enabled=False)
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(human),
            json=_event_payload(popup),
        )

        assert resp.status_code == 403, resp.text

    def test_admin_only_blocks_portal_published_creation(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(
            db, tenant_a, popup, can_publish_event=PublishPermission.ADMIN_ONLY
        )
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(human),
            json=_event_payload(popup, status=EventStatus.PUBLISHED),
        )

        assert resp.status_code == 403, resp.text

    def test_admin_only_blocks_portal_draft_creation(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        """admin_only locks the portal endpoint entirely — no drafts either."""
        popup = _make_popup(db, tenant_a)
        _set_event_settings(
            db, tenant_a, popup, can_publish_event=PublishPermission.ADMIN_ONLY
        )
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(human),
            json=_event_payload(popup, status=EventStatus.DRAFT),
        )

        assert resp.status_code == 403, resp.text


class TestApprovalRequiredVenue:
    """`booking_mode=approval_required` forces PENDING_APPROVAL but keeps the
    creator's chosen visibility (hiding is enforced by the status gate)."""

    def test_published_payload_downgraded_to_pending_keeps_visibility(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        venue = _make_venue(
            db,
            tenant_a,
            popup,
            status=VenueStatus.ACTIVE,
            booking_mode=VenueBookingMode.APPROVAL_REQUIRED,
        )
        human = _make_human(db, tenant_a)

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(human),
            json=_event_payload(
                popup,
                venue_id=venue.id,
                status=EventStatus.PUBLISHED,
                visibility=EventVisibility.PUBLIC,
            ),
        )

        assert resp.status_code == 201, resp.text
        body = resp.json()
        # Status is downgraded to pending, but the creator's visibility choice
        # is preserved (status gate keeps it out of the public feed meanwhile).
        assert body["status"] == EventStatus.PENDING_APPROVAL.value
        assert body["visibility"] == EventVisibility.PUBLIC.value


class TestApproveRejectTransitions:
    """POST /events/{id}/approve and /reject on PENDING_APPROVAL events."""

    def _pending_event(
        self,
        db: Session,
        tenant: Tenants,
        popup: Popups,
    ) -> Events:
        event = Events(
            tenant_id=tenant.id,
            popup_id=popup.id,
            owner_id=uuid.uuid4(),
            title="Pending Event",
            start_time="2026-05-05T14:00:00+00:00",
            end_time="2026-05-05T15:00:00+00:00",
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PENDING_APPROVAL,
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        return event

    def test_approve_promotes_to_published_and_preserves_visibility(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        # Creator asked for a public event; approval must keep that choice.
        event = self._pending_event(db, tenant_a, popup)
        event.visibility = EventVisibility.PUBLIC
        db.add(event)
        db.commit()

        resp = client.post(
            f"/api/v1/events/{event.id}/approve",
            headers=_auth(admin_token_tenant_a),
            json={"reason": "Looks good"},
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == EventStatus.PUBLISHED.value
        # Approval flips status only; the creator's visibility is preserved.
        assert body["visibility"] == EventVisibility.PUBLIC.value

    def test_approve_preserves_non_public_visibility(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        # A creator who deliberately chose a private/unlisted event keeps it
        # after approval — approval no longer forces it public.
        event = self._pending_event(db, tenant_a, popup)
        assert event.visibility == EventVisibility.UNLISTED

        resp = client.post(
            f"/api/v1/events/{event.id}/approve",
            headers=_auth(admin_token_tenant_a),
            json={"reason": "Looks good"},
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == EventStatus.PUBLISHED.value
        assert body["visibility"] == EventVisibility.UNLISTED.value

    def test_reject_sets_status_to_rejected(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        event = self._pending_event(db, tenant_a, popup)

        resp = client.post(
            f"/api/v1/events/{event.id}/reject",
            headers=_auth(admin_token_tenant_a),
            json={"reason": "Wrong venue"},
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == EventStatus.REJECTED.value
        assert body["rejection_reason"] == "Wrong venue"

    def test_reject_persists_rejection_reason_in_db(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        event = self._pending_event(db, tenant_a, popup)

        resp = client.post(
            f"/api/v1/events/{event.id}/reject",
            headers=_auth(admin_token_tenant_a),
            json={"reason": "Solapa con otro workshop"},
        )

        assert resp.status_code == 200, resp.text

        # The endpoint commits through its own session — expire identity-map
        # entries so the test session re-reads from the row instead of the
        # cached pre-reject snapshot.
        db.expire_all()
        stored = db.exec(select(Events).where(Events.id == event.id)).one()
        assert stored.status == EventStatus.REJECTED
        assert stored.rejection_reason == "Solapa con otro workshop"

    def test_approve_on_already_published_rejected(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=uuid.uuid4(),
            title="Already Published",
            start_time="2026-05-05T14:00:00+00:00",
            end_time="2026-05-05T15:00:00+00:00",
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        resp = client.post(
            f"/api/v1/events/{event.id}/approve",
            headers=_auth(admin_token_tenant_a),
            json={},
        )

        assert resp.status_code == 400, resp.text

    def test_portal_list_shows_owner_own_unlisted_pending_event(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        """Owner sees their own pending_approval (UNLISTED) event in the
        portal listing — other humans don't.
        """
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        other = _make_human(db, tenant_a)

        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="My Pending Event",
            start_time="2026-05-05T14:00:00+00:00",
            end_time="2026-05-05T15:00:00+00:00",
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PENDING_APPROVAL,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        owner_resp = client.get(
            "/api/v1/events/portal/events",
            headers=_human_auth(owner),
            params={"popup_id": str(popup.id)},
        )
        assert owner_resp.status_code == 200, owner_resp.text
        owner_ids = {row["id"] for row in owner_resp.json()["results"]}
        assert str(event.id) in owner_ids

        other_resp = client.get(
            "/api/v1/events/portal/events",
            headers=_human_auth(other),
            params={"popup_id": str(popup.id)},
        )
        assert other_resp.status_code == 200, other_resp.text
        other_ids = {row["id"] for row in other_resp.json()["results"]}
        assert str(event.id) not in other_ids

    def test_reject_on_already_cancelled_rejected(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=uuid.uuid4(),
            title="Cancelled",
            start_time="2026-05-05T14:00:00+00:00",
            end_time="2026-05-05T15:00:00+00:00",
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.CANCELLED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        resp = client.post(
            f"/api/v1/events/{event.id}/reject",
            headers=_auth(admin_token_tenant_a),
            json={},
        )

        assert resp.status_code == 400, resp.text


class TestEndToEndVisibilityConsistency:
    """Full portal-create → approve chain over HTTP.

    Validates that the visibility the creator picks survives the whole
    lifecycle: it is preserved while the event sits in PENDING_APPROVAL, the
    pending event is hidden from non-managers' listings by the status gate
    (not by overwriting visibility), and approval flips only the status —
    never the visibility.
    """

    def _list_ids(self, client: TestClient, popup: Popups, human: Humans) -> set[str]:
        resp = client.get(
            "/api/v1/events/portal/events",
            params={"popup_id": str(popup.id)},
            headers=_human_auth(human),
        )
        assert resp.status_code == 200, resp.text
        return {item["id"] for item in resp.json()["results"]}

    @pytest.mark.parametrize(
        "chosen",
        [
            EventVisibility.PUBLIC,
            EventVisibility.PRIVATE,
            EventVisibility.UNLISTED,
        ],
    )
    def test_create_then_approve_preserves_visibility(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
        chosen: EventVisibility,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        # Default event settings already set events_require_approval=True, so a
        # portal-created event is routed through the approval gate.
        _set_event_settings(db, tenant_a, popup)
        venue = _make_venue(db, tenant_a, popup)
        creator = _make_human(db, tenant_a)
        bystander = _make_human(db, tenant_a)

        # 1. Creator submits a "published" event with their chosen visibility.
        create = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(creator),
            json=_event_payload(
                popup,
                venue_id=venue.id,
                status=EventStatus.PUBLISHED,
                visibility=chosen,
            ),
        )
        assert create.status_code == 201, create.text
        body = create.json()
        event_id = body["id"]
        # Routed to pending, but the visibility choice is untouched.
        assert body["status"] == EventStatus.PENDING_APPROVAL.value
        assert body["visibility"] == chosen.value

        # 2. While pending, a bystander never sees it (status gate), whatever
        #    the chosen visibility; the creator (manager) still sees their own.
        assert event_id not in self._list_ids(client, popup, bystander)
        assert event_id in self._list_ids(client, popup, creator)

        # 3. Admin approves.
        approve = client.post(
            f"/api/v1/events/{event_id}/approve",
            headers=_auth(admin_token_tenant_a),
            json={"reason": "ok"},
        )
        assert approve.status_code == 200, approve.text
        approved = approve.json()
        # 4. Published, with the exact visibility the creator chose at submit.
        assert approved["status"] == EventStatus.PUBLISHED.value
        assert approved["visibility"] == chosen.value

        # 5. Post-approval listing matches the chosen visibility: a public
        #    event now shows to the bystander; private/unlisted stay hidden
        #    from a non-manager's listing. The creator always sees their own.
        bystander_ids = self._list_ids(client, popup, bystander)
        if chosen == EventVisibility.PUBLIC:
            assert event_id in bystander_ids
        else:
            assert event_id not in bystander_ids
        assert event_id in self._list_ids(client, popup, creator)


@pytest.mark.parametrize("event_status", ["draft", "pending_approval", "rejected"])
@pytest.mark.parametrize("visibility", ["public", "unlisted", "private"])
def test_unapproved_event_resources_are_manager_only(
    client, db, tenant_a, event_status, visibility
):
    popup = _make_popup(db, tenant_a)
    owner, host, collaborator, outsider = [_make_human(db, tenant_a) for _ in range(4)]
    event = Events(
        tenant_id=tenant_a.id,
        popup_id=popup.id,
        owner_id=owner.id,
        host_id=host.id,
        collaborator_ids=[collaborator.id],
        **{k: v for k, v in _event_payload(popup).items() if k != "popup_id"},
    )
    event.status = EventStatus(event_status)
    event.visibility = EventVisibility(visibility)
    db.add(event)
    db.commit()
    for viewer, expected in [
        (owner, 200),
        (host, 200),
        (collaborator, 200),
        (outsider, 404),
    ]:
        for path in [
            f"/api/v1/events/portal/events/{event.id}",
            f"/api/v1/events/portal/events/{event.id}/ics",
            f"/api/v1/event-participants/portal/participants?event_id={event.id}",
        ]:
            response = client.get(path, headers=_human_auth(viewer))
            assert response.status_code == expected, response.text


def test_pending_availability_is_opaque_but_still_occupied(client, db, tenant_a):
    popup = _make_popup(db, tenant_a)
    _set_event_settings(db, tenant_a, popup)
    venue = _make_venue(db, tenant_a, popup)
    owner, outsider = [_make_human(db, tenant_a) for _ in range(2)]
    response = client.post(
        "/api/v1/events/portal/events",
        headers=_human_auth(owner),
        json=_event_payload(popup, venue_id=venue.id, status=EventStatus.PUBLISHED),
    )
    assert response.status_code == 201, response.text
    event_id = response.json()["id"]
    for viewer, label in [(owner, "Portal Approval Event"), (outsider, None)]:
        availability = client.get(
            f"/api/v1/event-venues/portal/venues/{venue.id}/availability",
            headers=_human_auth(viewer),
            params={"start": "2026-05-05T00:00:00Z", "end": "2026-05-06T00:00:00Z"},
        )
        assert availability.status_code == 200, availability.text
        slots = [
            s for s in availability.json()["busy"] if s.get("event_id") == event_id
        ]
        assert slots
        assert all(s["label"] == label for s in slots)
    conflicts = client.post(
        "/api/v1/events/portal/events/check-availability",
        headers=_human_auth(outsider),
        json={
            "venue_id": str(venue.id),
            "start_time": "2026-05-05T14:00:00Z",
            "end_time": "2026-05-05T15:00:00Z",
        },
    )
    assert conflicts.status_code == 200, conflicts.text
    assert conflicts.json()["available"] is False
    assert conflicts.json()["conflicts"] == []
    assert len(conflicts.json()["opaque_conflicts"]) == 1
    listing = client.get(
        "/api/v1/events/portal/events",
        headers=_human_auth(outsider),
        params={"managed_only": True},
    )
    assert listing.status_code == 200, listing.text
    assert event_id not in {e["id"] for e in listing.json()["results"]}


class TestEventEditReapproval:
    """PATCH /events/portal/events/{id} re-triggers approval only when a
    sensitive field (date/time/venue) changes AND the resulting venue requires
    approval at the resulting time. Description-only edits and moves to a free
    venue never re-trigger; backoffice edits use a different handler entirely.
    """

    def _published_event(
        self,
        db: Session,
        tenant: Tenants,
        popup: Popups,
        owner: Humans,
        *,
        venue_id: uuid.UUID | None = None,
        start: str = "2026-05-05T14:00:00+00:00",
        end: str = "2026-05-05T15:00:00+00:00",
    ) -> Events:
        event = Events(
            tenant_id=tenant.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="Editable Event",
            start_time=start,
            end_time=end,
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
            **({"venue_id": venue_id} if venue_id else {}),
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        return event

    def _patch(
        self,
        client: TestClient,
        event_id: uuid.UUID,
        owner: Humans,
        body: dict,
    ):
        return client.patch(
            f"/api/v1/events/portal/events/{event_id}",
            headers=_human_auth(owner),
            json=body,
        )

    @pytest.mark.parametrize(
        "initial", [EventStatus.PENDING_APPROVAL, EventStatus.REJECTED]
    )
    def test_owner_cannot_publish_unapproved_event(self, client, db, tenant_a, initial):
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        event = self._published_event(db, tenant_a, popup, owner)
        event.status = initial
        db.add(event)
        db.commit()

        response = self._patch(client, event.id, owner, {"status": "published"})
        assert response.status_code == 403, response.text
        db.refresh(event)
        assert event.status == initial

    def test_edit_time_in_approval_venue_reapproves(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        event = self._published_event(db, tenant_a, popup, owner, venue_id=venue.id)

        resp = self._patch(
            client,
            event.id,
            owner,
            {
                "start_time": "2026-05-06T14:00:00+00:00",
                "end_time": "2026-05-06T15:00:00+00:00",
            },
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == EventStatus.PENDING_APPROVAL.value

    def test_move_to_approval_venue_reapproves(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        free_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.FREE
        )
        approval_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        event = self._published_event(
            db, tenant_a, popup, owner, venue_id=free_venue.id
        )

        resp = self._patch(
            client, event.id, owner, {"venue_id": str(approval_venue.id)}
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == EventStatus.PENDING_APPROVAL.value

    def test_edit_description_does_not_reapprove(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        event = self._published_event(db, tenant_a, popup, owner, venue_id=venue.id)

        resp = self._patch(client, event.id, owner, {"title": "A brand new title"})

        assert resp.status_code == 200, resp.text
        # Non-sensitive edit on an approval venue: stays published.
        assert resp.json()["status"] == EventStatus.PUBLISHED.value

    def test_move_to_free_venue_does_not_reapprove(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        approval_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        free_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.FREE
        )
        event = self._published_event(
            db, tenant_a, popup, owner, venue_id=approval_venue.id
        )

        resp = self._patch(client, event.id, owner, {"venue_id": str(free_venue.id)})

        assert resp.status_code == 200, resp.text
        # Moving to a free venue is a sensitive change but the resulting venue
        # does not require approval: stays published.
        assert resp.json()["status"] == EventStatus.PUBLISHED.value

    def test_edit_time_in_free_venue_does_not_reapprove(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        venue = _make_venue(db, tenant_a, popup, booking_mode=VenueBookingMode.FREE)
        event = self._published_event(db, tenant_a, popup, owner, venue_id=venue.id)

        resp = self._patch(
            client,
            event.id,
            owner,
            {
                "start_time": "2026-05-06T14:00:00+00:00",
                "end_time": "2026-05-06T15:00:00+00:00",
            },
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == EventStatus.PUBLISHED.value

    @pytest.mark.parametrize("popup_requires_approval", [False, True])
    def test_pending_event_move_to_free_venue_rechecks_approval(
        self, client, db, tenant_a, popup_requires_approval
    ):
        popup = _make_popup(db, tenant_a)
        settings = _set_event_settings(db, tenant_a, popup)
        settings.events_require_approval = popup_requires_approval
        db.add(settings)
        db.commit()
        owner = _make_human(db, tenant_a)
        approval_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        free_venue = _make_venue(db, tenant_a, popup)
        free_venue.capacity = 20
        db.add(free_venue)
        db.commit()
        created = client.post(
            "/api/v1/events/portal/events",
            headers=_human_auth(owner),
            json=_event_payload(
                popup, venue_id=approval_venue.id, status=EventStatus.PUBLISHED
            ),
        )
        assert created.status_code == 201, created.text
        assert created.json()["status"] == "pending_approval"
        event_id = created.json()["id"]

        moved = self._patch(client, event_id, owner, {"venue_id": str(free_venue.id)})
        expected = "pending_approval" if popup_requires_approval else "published"
        assert moved.status_code == 200, moved.text
        assert moved.json()["status"] == expected
        assert moved.json()["venue_id"] == str(free_venue.id)
        assert moved.json()["max_participant"] == 20

        for changes in (
            {"title": "Updated after moving"},
            {
                "start_time": "2026-05-06T14:00:00+00:00",
                "end_time": "2026-05-06T15:00:00+00:00",
            },
        ):
            edited = self._patch(client, event_id, owner, changes)
            assert edited.status_code == 200, edited.text
            assert edited.json()["status"] == expected

    @pytest.mark.parametrize(
        "initial", [EventStatus.REJECTED, EventStatus.CANCELLED, EventStatus.DRAFT]
    )
    def test_move_to_free_venue_does_not_publish_other_statuses(
        self, client, db, tenant_a, initial
    ):
        popup = _make_popup(db, tenant_a)
        settings = _set_event_settings(db, tenant_a, popup)
        settings.events_require_approval = False
        db.add(settings)
        db.commit()
        owner = _make_human(db, tenant_a)
        approval_venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        free_venue = _make_venue(db, tenant_a, popup)
        event = self._published_event(
            db, tenant_a, popup, owner, venue_id=approval_venue.id
        )
        event.status = initial
        db.add(event)
        db.commit()

        moved = self._patch(client, event.id, owner, {"venue_id": str(free_venue.id)})
        assert moved.status_code == 200, moved.text
        assert moved.json()["status"] == initial.value

    def test_pending_event_edit_does_not_double_escalate(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        owner = _make_human(db, tenant_a)
        venue = _make_venue(
            db, tenant_a, popup, booking_mode=VenueBookingMode.APPROVAL_REQUIRED
        )
        event = self._published_event(db, tenant_a, popup, owner, venue_id=venue.id)
        event.status = EventStatus.PENDING_APPROVAL
        db.add(event)
        db.commit()

        resp = self._patch(
            client,
            event.id,
            owner,
            {
                "start_time": "2026-05-06T14:00:00+00:00",
                "end_time": "2026-05-06T15:00:00+00:00",
            },
        )

        assert resp.status_code == 200, resp.text
        # Already pending: stays pending, no spurious re-notification path.
        assert resp.json()["status"] == EventStatus.PENDING_APPROVAL.value
