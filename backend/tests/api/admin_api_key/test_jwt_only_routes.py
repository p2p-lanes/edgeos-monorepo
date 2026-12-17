"""Admin API keys never act with their owner's role.

An admin API key is limited to its scopes and to its own tenant. Routes guarded
by the plain role dependencies (CurrentUser, CurrentAdmin, CurrentSuperadmin,
TenantSession, ...) authorize by the owner's role, so they must reject API keys
outright; only the scope-aware dependencies (CurrentAdminOrApiKey and friends)
accept them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.api_key import crud as api_key_crud
from app.api.api_key.models import ApiKeys
from app.api.audit_log.models import AuditLog
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from app.api.track.models import Tracks
from app.api.user.models import Users
from app.core.dependencies import users as user_deps
from app.core.security import ADMIN_API_KEY_SCOPES, get_token_payload
from app.main import application

ALL_SCOPES = sorted(ADMIN_API_KEY_SCOPES)
JWT_ONLY_DETAIL = "This endpoint requires a JWT session; API keys are not accepted."


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def superadmin_api_key_factory(
    db: Session, tenant_a: Tenants, superadmin_user: Users
) -> Generator[Callable[[list[str]], str]]:
    """Create API keys owned by a superadmin, bound to tenant A."""
    created_ids: list[uuid.UUID] = []

    def _factory(scopes: list[str]) -> str:
        raw = api_key_crud.generate_raw_key()
        row = ApiKeys(
            tenant_id=tenant_a.id,
            human_id=None,
            user_id=superadmin_user.id,
            name=f"superadmin-key-{uuid.uuid4().hex[:6]}",
            key_hash=api_key_crud.hash_key(raw),
            prefix=api_key_crud.display_prefix(raw),
            scopes=scopes,
        )
        db.add(row)
        db.commit()
        created_ids.append(row.id)
        return raw

    yield _factory

    for key_id in created_ids:
        row = db.get(ApiKeys, key_id)
        if row:
            db.delete(row)
    db.commit()


class TestTenantCredentials:
    def test_superadmin_key_cannot_read_other_tenant_credentials(
        self,
        client: TestClient,
        superadmin_api_key_factory,
        tenant_b: Tenants,
    ) -> None:
        raw = superadmin_api_key_factory(["events:read"])
        resp = client.get(
            f"/api/v1/tenants/{tenant_b.id}/credentials", headers=_bearer(raw)
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL

    def test_superadmin_key_with_every_scope_cannot_read_own_tenant_credentials(
        self,
        client: TestClient,
        superadmin_api_key_factory,
        tenant_a: Tenants,
    ) -> None:
        raw = superadmin_api_key_factory(ALL_SCOPES)
        resp = client.get(
            f"/api/v1/tenants/{tenant_a.id}/credentials", headers=_bearer(raw)
        )
        assert resp.status_code == 403, resp.text

    def test_admin_key_cannot_read_own_tenant_credentials(
        self,
        client: TestClient,
        admin_api_key_factory,
        tenant_a: Tenants,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=ALL_SCOPES)
        resp = client.get(
            f"/api/v1/tenants/{tenant_a.id}/credentials", headers=_bearer(raw)
        )
        assert resp.status_code == 403, resp.text

    def test_superadmin_jwt_still_reads_credentials(
        self,
        client: TestClient,
        superadmin_token: str,
        tenant_b: Tenants,
    ) -> None:
        resp = client.get(
            f"/api/v1/tenants/{tenant_b.id}/credentials",
            headers=_bearer(superadmin_token),
        )
        assert resp.status_code == 200, resp.text
        types = {c["credential_type"] for c in resp.json()["credentials"]}
        assert types == {"crud", "readonly"}


class TestRoleGuardedRoutes:
    def test_superadmin_key_cannot_list_tenants(
        self,
        client: TestClient,
        superadmin_api_key_factory,
    ) -> None:
        raw = superadmin_api_key_factory(ALL_SCOPES)
        resp = client.get("/api/v1/tenants", headers=_bearer(raw))
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL

    def test_superadmin_key_cannot_switch_tenant_with_header(
        self,
        client: TestClient,
        superadmin_api_key_factory,
        tenant_b: Tenants,
        popup_tenant_b: Popups,
    ) -> None:
        """A key bound to tenant A must not open a tenant B session via X-Tenant-Id."""
        raw = superadmin_api_key_factory(ALL_SCOPES)
        resp = client.get(
            "/api/v1/outbound-webhooks",
            headers={**_bearer(raw), "X-Tenant-Id": str(tenant_b.id)},
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/sales-flows/readiness"),  # CurrentOperator
            ("POST", "/api/v1/sales-flows"),  # CurrentWriter
            ("POST", "/api/v1/attendees/check-in/ABC123"),  # CurrentCheckInOperator
            ("GET", "/api/v1/users/me"),  # CurrentUser
        ],
    )
    def test_admin_key_with_every_scope_rejected_by_role_guards(
        self,
        client: TestClient,
        admin_api_key_factory,
        popup_tenant_a: Popups,
        method: str,
        path: str,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=ALL_SCOPES)
        resp = client.request(
            method,
            path,
            params={"popup_id": str(popup_tenant_a.id)},
            json={},
            headers=_bearer(raw),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL

    def test_admin_key_cannot_grant_application_credit(
        self,
        client: TestClient,
        admin_api_key_factory,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=["applications:write"])
        resp = client.post(
            f"/api/v1/applications/{uuid.uuid4()}/credit",
            json={"amount": "10"},
            headers=_bearer(raw),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL


class TestScopedRoutesStillAcceptKeys:
    def test_admin_key_with_scope_reaches_scoped_route(
        self,
        client: TestClient,
        admin_api_key_factory,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=["attendees:read"])
        resp = client.get("/api/v1/attendees", headers=_bearer(raw))
        assert resp.status_code == 200, resp.text

    def test_admin_key_without_scope_is_rejected_on_scoped_route(
        self,
        client: TestClient,
        admin_api_key_factory,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=["events:read"])
        resp = client.get("/api/v1/attendees", headers=_bearer(raw))
        assert resp.status_code == 403, resp.text
        assert "lacks required scope" in resp.json()["detail"]

    def test_admin_key_with_write_scope_creates_in_its_tenant(
        self,
        client: TestClient,
        db: Session,
        admin_api_key_factory,
        popup_tenant_a: Popups,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=["tracks:write"])
        name = f"key-track-{uuid.uuid4().hex[:6]}"
        resp = client.post(
            "/api/v1/tracks",
            json={"popup_id": str(popup_tenant_a.id), "name": name},
            headers=_bearer(raw),
        )
        assert resp.status_code in (200, 201), resp.text
        track = db.get(Tracks, uuid.UUID(resp.json()["id"]))
        assert track is not None
        db.delete(track)
        db.commit()

    def test_superadmin_key_on_scoped_route_stays_in_its_tenant(
        self,
        client: TestClient,
        db: Session,
        superadmin_api_key_factory,
        tenant_a: Tenants,
        tenant_b: Tenants,
        popup_tenant_a: Popups,
        popup_tenant_b: Popups,
    ) -> None:
        """Scoped routes use the key's tenant and ignore X-Tenant-Id."""
        marker = uuid.uuid4().hex[:6]
        track_a = Tracks(
            tenant_id=tenant_a.id, popup_id=popup_tenant_a.id, name=f"a-{marker}"
        )
        track_b = Tracks(
            tenant_id=tenant_b.id, popup_id=popup_tenant_b.id, name=f"b-{marker}"
        )
        db.add(track_a)
        db.add(track_b)
        db.commit()
        try:
            raw = superadmin_api_key_factory(["tracks:read"])
            resp = client.get(
                "/api/v1/tracks",
                params={"limit": 1000},
                headers={**_bearer(raw), "X-Tenant-Id": str(tenant_b.id)},
            )
            assert resp.status_code == 200, resp.text
            names = {t["name"] for t in resp.json()["results"]}
            assert f"a-{marker}" in names
            assert f"b-{marker}" not in names
        finally:
            db.delete(db.get(Tracks, track_a.id))
            db.delete(db.get(Tracks, track_b.id))
            db.commit()


class TestJwtOnlySensitiveRoutes:
    @pytest.mark.parametrize("method", ["GET", "PUT"])
    def test_admin_key_cannot_touch_event_admin_notes(
        self,
        client: TestClient,
        admin_api_key_factory,
        method: str,
    ) -> None:
        _, raw = admin_api_key_factory(scopes=ALL_SCOPES)
        resp = client.request(
            method,
            f"/api/v1/events/{uuid.uuid4()}/admin-notes",
            json={"admin_notes": "x"},
            headers=_bearer(raw),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == JWT_ONLY_DETAIL


class TestRoleOrApiKeyRoutes:
    """Routes open to scoped keys that keep their own JWT role rule."""

    @pytest.mark.parametrize(
        ("path", "scope", "other_scope"),
        [
            ("/api/v1/audit-logs", "audit_logs:read", "applications:read"),
            ("/api/v1/sales-flows", "products:read", "products:write"),
            (
                "/api/v1/applications/{random}/comments",
                "applications:read",
                "humans:read",
            ),
            (
                "/api/v1/applications/{random}/reviews",
                "applications:read",
                "humans:read",
            ),
            ("/api/v1/humans/{random}/comments", "humans:read", "applications:read"),
        ],
    )
    def test_key_needs_the_scope(
        self,
        client: TestClient,
        admin_api_key_factory,
        popup_tenant_a: Popups,
        path: str,
        scope: str,
        other_scope: str,
    ) -> None:
        url = path.format(random=uuid.uuid4())
        params = {"popup_id": str(popup_tenant_a.id)}
        _, with_scope = admin_api_key_factory(scopes=[scope])
        resp = client.get(url, params=params, headers=_bearer(with_scope))
        # 404 for the random ids: authorization passed, the row does not exist.
        assert resp.status_code in (200, 404), resp.text

        _, without_scope = admin_api_key_factory(scopes=[other_scope])
        resp = client.get(url, params=params, headers=_bearer(without_scope))
        assert resp.status_code == 403, resp.text
        assert "lacks required scope" in resp.json()["detail"]

    def test_audit_logs_key_sees_only_its_tenant(
        self,
        client: TestClient,
        db: Session,
        superadmin_api_key_factory,
        tenant_a: Tenants,
        tenant_b: Tenants,
    ) -> None:
        marker = f"audit-{uuid.uuid4().hex[:8]}"
        rows = [
            AuditLog(
                tenant_id=tenant.id,
                source="test",
                actor_type="system",
                action="test.event",
                entity_type="test",
                entity_label=f"{marker}-{label}",
            )
            for tenant, label in ((tenant_a, "a"), (tenant_b, "b"))
        ]
        for row in rows:
            db.add(row)
        db.commit()
        try:
            raw = superadmin_api_key_factory(["audit_logs:read"])
            resp = client.get(
                "/api/v1/audit-logs",
                params={"search": marker},
                headers={**_bearer(raw), "X-Tenant-Id": str(tenant_b.id)},
            )
            assert resp.status_code == 200, resp.text
            labels = {r["entity_label"] for r in resp.json()["results"]}
            assert labels == {f"{marker}-a"}
        finally:
            for row in rows:
                db.delete(db.get(AuditLog, row.id))
            db.commit()

    def test_audit_logs_jwt_still_requires_admin(
        self,
        client: TestClient,
        operator_token_tenant_a: str,
        admin_token_tenant_a: str,
    ) -> None:
        resp = client.get(
            "/api/v1/audit-logs", headers=_bearer(operator_token_tenant_a)
        )
        assert resp.status_code == 403, resp.text
        resp = client.get("/api/v1/audit-logs", headers=_bearer(admin_token_tenant_a))
        assert resp.status_code == 200, resp.text


def _dependency_calls(route: APIRoute) -> set:
    calls: set = set()
    pending = list(route.dependant.dependencies)
    while pending:
        dep = pending.pop()
        calls.add(dep.call)
        pending.extend(dep.dependencies)
    return calls


_SCOPE_AWARE_FACTORIES = (
    "CurrentAdminOrApiKey.",
    "CurrentCheckInOrApiKey.",
    "CurrentRoleOrApiKey.",
    "get_admin_or_api_key_tenant_session.",
    "get_check_in_or_api_key_tenant_session.",
    "get_role_or_api_key_tenant_session.",
)


def test_every_authenticated_route_has_a_key_aware_guard() -> None:
    """Every route that reads the bearer token must authorize it through a guard
    that handles API keys: a JWT-only user guard (get_current_user and the role
    guards on top of it), the human guard (portal keys are whitelisted in
    core.security), or a scope-aware admin guard. A route that resolved a user
    from the token on its own could authorize an API key by its owner's role.
    """
    unguarded = []
    for route in application.routes:
        if not isinstance(route, APIRoute):
            continue
        calls = _dependency_calls(route)
        if get_token_payload not in calls:
            continue
        guarded = (
            user_deps.get_current_user in calls
            or user_deps.get_current_human in calls
            or user_deps.get_current_human_main_session in calls
            or any(
                getattr(c, "__qualname__", "").startswith(_SCOPE_AWARE_FACTORIES)
                for c in calls
            )
        )
        if not guarded:
            unguarded.append(f"{sorted(route.methods)} {route.path}")
    assert unguarded == [], unguarded
