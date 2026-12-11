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
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.api_key import crud as api_key_crud
from app.api.api_key.models import ApiKeys
from app.api.tenant.models import Tenants
from app.api.user.models import Users
from app.core.security import ADMIN_API_KEY_SCOPES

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
    ) -> None:
        """A key bound to tenant A must not reach tenant B through X-Tenant-Id."""
        raw = superadmin_api_key_factory(ALL_SCOPES)
        resp = client.get(
            f"/api/v1/tenants/{tenant_b.id}",
            headers={**_bearer(raw), "X-Tenant-Id": str(tenant_b.id)},
        )
        assert resp.status_code == 403, resp.text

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
