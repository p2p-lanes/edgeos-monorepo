from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.api_key import crud as api_key_crud
from app.api.api_key.models import ApiKeys
from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.event.models import EventInvitations, Events
from app.api.event.schemas import EventStatus, EventVisibility
from app.api.event_settings.models import EventSettings
from app.api.event_settings.schemas import PublishPermission
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.product.models import Products
from app.api.shared.enums import HumanRating
from app.api.tenant.models import Tenants
from tests._flow_helpers import application_flow_id


def _pat_auth(raw_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {raw_key}"}


def _make_popup(db: Session, tenant: Tenants) -> Popups:
    popup = Popups(
        status=PopupStatus.active,
        name=f"PAT Test {uuid.uuid4().hex[:6]}",
        slug=f"pat-{uuid.uuid4().hex[:10]}",
        tenant_id=tenant.id,
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    return popup


def _give_ticket(
    db: Session, tenant: Tenants, popup: Popups, human: Humans
) -> Attendees:
    """Seed a purchased ticket for ``human`` in ``popup``.

    Portal RSVP registration requires the human to hold a ticket for the
    event's popup, so the success-path register test must seed one.
    """
    product = Products(
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"Ticket {uuid.uuid4().hex[:6]}",
        slug=f"ticket-{uuid.uuid4().hex[:10]}",
        price=Decimal("100.00"),
    )
    db.add(product)
    db.commit()
    db.refresh(product)

    attendee = Attendees(
        tenant_id=tenant.id,
        popup_id=popup.id,
        human_id=human.id,
        name="PAT Ticket Holder",
        email=human.email,
    )
    db.add(attendee)
    db.commit()
    db.refresh(attendee)

    db.add(
        AttendeeProducts(
            tenant_id=tenant.id,
            attendee_id=attendee.id,
            product_id=product.id,
            product_category_snapshot="ticket",
            check_in_code=uuid.uuid4().hex[:10],
        )
    )
    db.commit()
    return attendee


def _set_event_settings(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    *,
    event_enabled: bool = True,
    can_publish_event: PublishPermission = PublishPermission.EVERYONE,
    events_require_approval: bool = True,
) -> EventSettings:
    existing = db.exec(
        select(EventSettings).where(EventSettings.popup_id == popup.id)
    ).first()
    if existing:
        db.delete(existing)
        db.commit()

    row = EventSettings(
        tenant_id=tenant.id,
        popup_id=popup.id,
        event_enabled=event_enabled,
        can_publish_event=can_publish_event,
        events_require_approval=events_require_approval,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _make_human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"pat-{uuid.uuid4().hex[:8]}@test.com",
        first_name="PAT",
        last_name="Human",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_pat(
    db: Session,
    tenant: Tenants,
    human: Humans,
    popup: Popups,
    *,
    scopes: list[str] | None = None,
) -> str:
    _row, raw = api_key_crud.create_for_human(
        db,
        tenant_id=tenant.id,
        human_id=human.id,
        popup_id=popup.id,
        name="test pat",
        expires_at=None,
        scopes=scopes or ["events:read"],
    )
    return raw


def _accept_application(
    db: Session, tenant: Tenants, popup: Popups, human: Humans
) -> None:
    """Seed an accepted application so the human is a member of the popup.

    API key creation requires popup membership (accepted application,
    attendee ticket, payment, or companion access).
    """
    from app.api.application.models import Applications
    from app.api.application.schemas import ApplicationStatus

    db.add(
        Applications(
            sales_flow_id=application_flow_id(db, popup.id),
            tenant_id=tenant.id,
            popup_id=popup.id,
            human_id=human.id,
            status=ApplicationStatus.ACCEPTED.value,
        )
    )
    db.commit()


def _event_payload(popup: Popups) -> dict[str, str]:
    start = datetime.now(UTC) + timedelta(days=10)
    end = start + timedelta(hours=1)
    return {
        "popup_id": str(popup.id),
        "title": "PAT Event",
        "custom_location_name": "Community garden",
        "custom_location_url": "https://example.com/garden",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "timezone": "UTC",
        "visibility": EventVisibility.PUBLIC.value,
        "status": EventStatus.PUBLISHED.value,
    }


class TestApiKeyPolicy:
    def test_pat_can_access_allowed_event_route(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.get(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 200, resp.text

    def test_pat_cannot_access_non_event_routes(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.get(
            "/api/v1/applications/my/applications",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 403, resp.text
        assert "restricted to approved automation routes" in resp.json()["detail"]

    def test_pat_event_respects_event_settings_approval(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup, events_require_approval=True)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(
            db,
            tenant_a,
            human,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
            json=_event_payload(popup),
        )

        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == EventStatus.PENDING_APPROVAL.value
        assert body["visibility"] == EventVisibility.PUBLIC.value
        assert body["owner_id"] == str(human.id)

        publish = client.patch(
            f"/api/v1/events/portal/events/{body['id']}",
            headers=_pat_auth(raw_key),
            json={"status": "published"},
        )
        assert publish.status_code == 403

        db.expire_all()
        row = db.get(Events, uuid.UUID(body["id"]))
        assert row is not None
        assert row.status == EventStatus.PENDING_APPROVAL
        assert row.visibility == EventVisibility.PUBLIC

    def test_pat_event_does_not_require_approval_when_settings_disabled(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup, events_require_approval=False)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(
            db,
            tenant_a,
            human,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
            json=_event_payload(popup),
        )

        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == EventStatus.PUBLISHED.value
        assert body["visibility"] == EventVisibility.PUBLIC.value

        db.expire_all()
        row = db.get(Events, uuid.UUID(body["id"]))
        assert row is not None
        assert row.status == EventStatus.PUBLISHED
        assert row.visibility == EventVisibility.PUBLIC

    def test_pat_without_write_scope_cannot_create_event(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.post(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
            json=_event_payload(popup),
        )

        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == "API key lacks required scope: events:write"

    @pytest.mark.parametrize(
        "restriction", ["missing_settings", "disabled", "admin_only", "other_popup"]
    )
    def test_pat_creation_respects_popup_policy(
        self, client, db, tenant_a, restriction
    ):
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        key = _make_pat(db, tenant_a, human, popup, scopes=["events:write"])
        if restriction == "disabled":
            _set_event_settings(db, tenant_a, popup, event_enabled=False)
        elif restriction == "admin_only":
            _set_event_settings(
                db, tenant_a, popup, can_publish_event=PublishPermission.ADMIN_ONLY
            )
        elif restriction == "other_popup":
            popup = _make_popup(db, tenant_a)
        response = client.post(
            "/api/v1/events/portal/events",
            headers=_pat_auth(key),
            json=_event_payload(popup),
        )
        assert response.status_code == (
            201 if restriction == "missing_settings" else 403
        ), response.text
        if restriction == "missing_settings":
            assert response.json()["status"] == "pending_approval"

    def test_pat_with_rsvp_scope_can_register(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=uuid.uuid4(),
            title="Scoped RSVP Event",
            start_time=datetime.now(UTC) + timedelta(days=2),
            end_time=datetime.now(UTC) + timedelta(days=2, hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        human = _make_human(db, tenant_a)
        _give_ticket(db, tenant_a, popup, human)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["rsvp:write"])

        resp = client.post(
            f"/api/v1/event-participants/portal/register/{event.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 200, resp.text

    def test_red_flag_human_cannot_create_api_key(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        from app.core.security import create_access_token

        human = _make_human(db, tenant_a)
        human.rating = HumanRating.RED_FLAG
        db.add(human)
        db.commit()
        db.refresh(human)

        token = create_access_token(subject=human.id, token_type="human")
        resp = client.post(
            "/api/v1/api-keys",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "blocked",
                "scopes": ["events:read"],
                # The red-flag guard fires before the popup is resolved.
                "popup_id": str(uuid.uuid4()),
            },
        )

        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == "API keys are not available for this account."

    def test_write_scope_api_key_defaults_expiry_when_omitted(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        from app.api.api_key.schemas import MAX_WRITE_SCOPE_LIFETIME_DAYS
        from app.core.security import create_access_token

        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        _accept_application(db, tenant_a, popup, human)
        token = create_access_token(subject=human.id, token_type="human")

        resp = client.post(
            "/api/v1/api-keys",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "writer",
                "scopes": ["events:read", "events:write"],
                "popup_id": str(popup.id),
            },
        )

        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["expires_at"] is not None
        # Server-owned lifetime: roughly ``now + MAX_WRITE_SCOPE_LIFETIME_DAYS``,
        # with a small skew tolerance for the round-trip.
        expires_at = datetime.fromisoformat(body["expires_at"])
        expected = datetime.now(UTC) + timedelta(days=MAX_WRITE_SCOPE_LIFETIME_DAYS)
        assert abs((expires_at - expected).total_seconds()) < 60

    def test_write_scope_api_key_rejects_long_expiry(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        from app.api.api_key.schemas import MAX_WRITE_SCOPE_LIFETIME_DAYS
        from app.core.security import create_access_token

        human = _make_human(db, tenant_a)
        token = create_access_token(subject=human.id, token_type="human")
        # Just past the policy max — the field validator must still reject
        # an explicit value beyond the server's lifetime ceiling.
        expires_at = (
            datetime.now(UTC) + timedelta(days=MAX_WRITE_SCOPE_LIFETIME_DAYS + 10)
        ).isoformat()

        resp = client.post(
            "/api/v1/api-keys",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "writer",
                "scopes": ["events:read", "events:write"],
                "expires_at": expires_at,
                # Validation fails before the popup is resolved.
                "popup_id": str(uuid.uuid4()),
            },
        )

        assert resp.status_code == 422, resp.text

    def test_admin_can_revoke_all_api_keys_for_human(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.post(
            f"/api/v1/humans/{human.id}/api-keys/revoke",
            headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
        )

        assert resp.status_code == 204, resp.text

        db.expire_all()
        rows = list(db.exec(select(ApiKeys).where(ApiKeys.human_id == human.id)).all())
        assert rows
        assert all(row.revoked_at is not None for row in rows)

        denied = client.get(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
        )
        assert denied.status_code == 401, denied.text

    def test_admin_can_list_human_api_keys(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        _make_pat(db, tenant_a, human, popup, scopes=["events:read"])
        _make_pat(
            db,
            tenant_a,
            human,
            popup,
            scopes=["events:read", "rsvp:write"],
        )

        resp = client.get(
            f"/api/v1/humans/{human.id}/api-keys",
            headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 2
        assert all("key" not in row for row in body)

    def test_pat_can_patch_own_event(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        _set_event_settings(db, tenant_a, popup, events_require_approval=False)
        human = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=human.id,
            title="Before",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(
            db,
            tenant_a,
            human,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.patch(
            f"/api/v1/events/portal/events/{event.id}",
            headers=_pat_auth(raw_key),
            json={"title": "After"},
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["title"] == "After"

        db.expire_all()
        row = db.get(Events, event.id)
        assert row is not None
        assert row.title == "After"

    def test_pat_cannot_patch_others_event(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        attacker = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="Owned",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(
            db,
            tenant_a,
            attacker,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.patch(
            f"/api/v1/events/portal/events/{event.id}",
            headers=_pat_auth(raw_key),
            json={"title": "Hijack"},
        )

        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == "Only the event owner or host can edit"

    def test_pat_patch_requires_events_write_scope(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=human.id,
            title="ReadScopeOnly",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.patch(
            f"/api/v1/events/portal/events/{event.id}",
            headers=_pat_auth(raw_key),
            json={"title": "Nope"},
        )

        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == "API key lacks required scope: events:write"

    def test_pat_can_cancel_own_event(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=human.id,
            title="Cancelable",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.PUBLIC,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(
            db,
            tenant_a,
            human,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.post(
            f"/api/v1/events/portal/events/{event.id}/cancel",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == EventStatus.CANCELLED.value

        db.expire_all()
        row = db.get(Events, event.id)
        assert row is not None
        assert row.status == EventStatus.CANCELLED

    def test_pat_can_bulk_invite(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        invitee = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="InviteHere",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(
            db,
            tenant_a,
            owner,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.post(
            f"/api/v1/events/portal/events/{event.id}/invitations",
            headers=_pat_auth(raw_key),
            json={"emails": [invitee.email]},
        )

        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert len(body["invited"]) == 1
        assert body["invited"][0]["human_id"] == str(invitee.id)

    def test_pat_can_list_invitations(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        invitee = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="ListInvites",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.add(
            EventInvitations(
                tenant_id=tenant_a.id,
                event_id=event.id,
                human_id=invitee.id,
                invited_by=owner.id,
            )
        )
        db.commit()
        db.refresh(event)

        raw_key = _make_pat(db, tenant_a, owner, popup, scopes=["events:read"])

        resp = client.get(
            f"/api/v1/events/portal/events/{event.id}/invitations",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 1
        assert body[0]["human_id"] == str(invitee.id)

    def test_pat_can_delete_invitation(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        invitee = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="DeleteInvite",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        inv = EventInvitations(
            tenant_id=tenant_a.id,
            event_id=event.id,
            human_id=invitee.id,
            invited_by=owner.id,
        )
        db.add(inv)
        db.commit()
        db.refresh(inv)

        raw_key = _make_pat(
            db,
            tenant_a,
            owner,
            popup,
            scopes=["events:read", "events:write"],
        )

        resp = client.delete(
            f"/api/v1/events/portal/events/{event.id}/invitations/{inv.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 204, resp.text

        inv_id = inv.id
        db.expunge(inv)
        remaining = db.exec(
            select(EventInvitations).where(EventInvitations.id == inv_id)
        ).first()
        assert remaining is None

    def test_pat_invitation_routes_require_ownership(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        owner = _make_human(db, tenant_a)
        attacker = _make_human(db, tenant_a)
        invitee = _make_human(db, tenant_a)
        event = Events(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            owner_id=owner.id,
            title="OwnedInvites",
            start_time=datetime.now(UTC) + timedelta(days=3),
            end_time=datetime.now(UTC) + timedelta(days=3, hours=1),
            timezone="UTC",
            visibility=EventVisibility.UNLISTED,
            status=EventStatus.PUBLISHED,
        )
        db.add(event)
        db.commit()
        db.refresh(event)

        inv = EventInvitations(
            tenant_id=tenant_a.id,
            event_id=event.id,
            human_id=invitee.id,
            invited_by=owner.id,
        )
        db.add(inv)
        db.commit()
        db.refresh(inv)

        raw_key = _make_pat(
            db,
            tenant_a,
            attacker,
            popup,
            scopes=["events:read", "events:write"],
        )

        post_resp = client.post(
            f"/api/v1/events/portal/events/{event.id}/invitations",
            headers=_pat_auth(raw_key),
            json={"emails": [invitee.email]},
        )
        assert post_resp.status_code == 403, post_resp.text
        assert (
            post_resp.json()["detail"]
            == "Only the event owner or host can manage invitations"
        )

        del_resp = client.delete(
            f"/api/v1/events/portal/events/{event.id}/invitations/{inv.id}",
            headers=_pat_auth(raw_key),
        )
        assert del_resp.status_code == 403, del_resp.text
        assert (
            del_resp.json()["detail"]
            == "Only the event owner or host can manage invitations"
        )

    def test_flagging_human_revokes_existing_api_keys(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.patch(
            f"/api/v1/humans/{human.id}",
            headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
            json={"rating": "red_flag"},
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["red_flag"] is True

        db.expire_all()
        rows = list(db.exec(select(ApiKeys).where(ApiKeys.human_id == human.id)).all())
        assert rows
        assert all(row.revoked_at is not None for row in rows)

        denied = client.get(
            "/api/v1/events/portal/events",
            headers=_pat_auth(raw_key),
        )
        assert denied.status_code == 401, denied.text


def _make_directory_popup(db: Session, tenant: Tenants) -> Popups:
    popup = _make_popup(db, tenant)
    popup.show_attendee_directory = True
    db.add(popup)
    db.commit()
    # The directory only exists where people apply.
    application_flow_id(db, popup.id)
    db.refresh(popup)
    return popup


def _accept_into_popup(db: Session, popup: Popups, human: Humans) -> None:
    db.add(
        Applications(
            tenant_id=popup.tenant_id,
            popup_id=popup.id,
            human_id=human.id,
            sales_flow_id=application_flow_id(db, popup.id),
            status=ApplicationStatus.ACCEPTED.value,
        )
    )
    db.commit()


class TestDirectoryApiKeyScope:
    def test_directory_scope_can_list_directory(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_directory_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        _accept_into_popup(db, popup, human)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["directory:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{popup.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 200, resp.text
        assert "results" in resp.json()

    def test_directory_scope_needs_a_participating_owner(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        # The key's owner holds no ticket and no accepted application here.
        popup = _make_directory_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["directory:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{popup.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 403, resp.text
        assert "results" not in resp.json()

    def test_events_scope_cannot_list_directory(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_directory_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["events:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{popup.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 403, resp.text
        assert "directory:read" in resp.json()["detail"]

    def test_directory_scope_is_bound_to_key_popup(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_directory_popup(db, tenant_a)
        other_popup = _make_directory_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["directory:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{other_popup.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 403, resp.text
        assert "does not have access to this popup" in resp.json()["detail"]

    def test_directory_scope_respects_disabled_directory(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        popup = _make_popup(db, tenant_a)
        application_flow_id(db, popup.id)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["directory:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{popup.id}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 404, resp.text

    @pytest.mark.parametrize("suffix", ["csv", "profile-data"])
    def test_directory_scope_does_not_open_sibling_routes(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        suffix: str,
    ) -> None:
        popup = _make_directory_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        raw_key = _make_pat(db, tenant_a, human, popup, scopes=["directory:read"])

        resp = client.get(
            f"/api/v1/applications/my/directory/{popup.id}/{suffix}",
            headers=_pat_auth(raw_key),
        )

        assert resp.status_code == 403, resp.text
        assert "restricted to approved automation routes" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("route", "exact", "path", "expected"),
    [
        ("/api/v1/x/{id}", True, "/api/v1/x/abc", True),
        ("/api/v1/x/{id}", True, "/api/v1/x/abc/csv", False),
        ("/api/v1/x/{id}", True, "/api/v1/x/", False),
        ("/api/v1/x/{id}", False, "/api/v1/x/abc/csv", True),
        ("/api/v1/x/{id}", True, "/api/v1/y/abc", False),
        ("/api/v1/x", True, "/api/v1/x", True),
        ("/api/v1/x/", False, "/api/v1/x/abc", True),
    ],
)
def test_pat_route_matches(route: str, exact: bool, path: str, expected: bool) -> None:
    from app.core.security import pat_route_matches

    assert pat_route_matches(route, exact, path) is expected
