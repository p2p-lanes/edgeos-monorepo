"""OPERATOR behaviour beyond the role gate.

OPERATOR sits between ADMIN and VIEWER: it runs day-to-day operations but
cannot touch structural settings or manage peers or anyone above it. The
status-only role gates live in test_role_matrix.py.
"""

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.mark.usefixtures("admin_user_tenant_a", "operator_user_tenant_a")
def test_operator_list_users_excludes_admins_and_peers(
    client: TestClient,
    operator_token_tenant_a: str,
) -> None:
    """OPERATOR only sees the roles it can manage: VIEWER and CHECK_IN_CONTROLLER."""
    response = client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {operator_token_tenant_a}"},
    )
    assert response.status_code == 200, response.text
    roles_seen = {u["role"] for u in response.json()["results"]}
    assert roles_seen.issubset({"viewer", "check_in_controller"}), (
        f"OPERATOR list_users returned forbidden roles: {roles_seen}"
    )


def test_operator_writes_through_crud_tenant_credentials(
    client: TestClient,
    operator_token_tenant_a: str,
) -> None:
    """OPERATOR gets CRUD (not READONLY) tenant DB credentials.

    Creating a coupon forces a write through TenantSession: a READONLY
    credential would surface as a 500 (permission denied) instead of a
    validation or not-found error.
    """
    response = client.post(
        "/api/v1/coupons",
        headers={"Authorization": f"Bearer {operator_token_tenant_a}"},
        json={
            "code": f"OP-{uuid.uuid4().hex[:6].upper()}",
            "popup_id": str(uuid.uuid4()),
            "discount_value": 10,
            "discount_type": "percentage",
        },
    )
    assert response.status_code != 403, (
        f"OPERATOR must not get 403 on POST /coupons: {response.text}"
    )
    assert response.status_code != 500, (
        f"OPERATOR must not get 500 (likely READONLY DB role) on POST /coupons: "
        f"{response.text}"
    )
