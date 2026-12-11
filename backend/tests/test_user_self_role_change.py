"""Users cannot change their own role through PATCH /users/{id}.

The backoffice already disables the role field when a user edits themselves;
the API enforces the same rule for every role, superadmins included. Other
fields on your own user, and re-sending your current role, stay allowed.
"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.shared.enums import UserRole
from app.api.tenant.models import Tenants
from app.api.user.models import Users
from app.core.security import create_access_token
from tests._role_assertions import assert_forbidden


def _make_user(db: Session, role: UserRole, tenant_id: uuid.UUID | None) -> Users:
    user = Users(
        email=f"self-role-{uuid.uuid4().hex[:8]}@test.com",
        role=role,
        tenant_id=tenant_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _token(user: Users) -> str:
    return create_access_token(subject=user.id, token_type="user")


def _auth(user: Users) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(user)}"}


class TestSelfRoleChange:
    def test_admin_cannot_change_own_role(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        admin = _make_user(db, UserRole.ADMIN, tenant_a.id)

        assert_forbidden(
            client,
            "PATCH",
            f"/api/v1/users/{admin.id}",
            _token(admin),
            json={"role": UserRole.VIEWER.value},
            expected_detail_substring="cannot change your own role",
        )

        db.refresh(admin)
        assert admin.role == UserRole.ADMIN

    def test_operator_cannot_change_own_role_within_hierarchy(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        operator = _make_user(db, UserRole.OPERATOR, tenant_a.id)

        assert_forbidden(
            client,
            "PATCH",
            f"/api/v1/users/{operator.id}",
            _token(operator),
            json={"role": UserRole.VIEWER.value},
            expected_detail_substring="cannot change your own role",
        )

    def test_superadmin_cannot_change_own_role(
        self, client: TestClient, db: Session
    ) -> None:
        superadmin = _make_user(db, UserRole.SUPERADMIN, None)

        assert_forbidden(
            client,
            "PATCH",
            f"/api/v1/users/{superadmin.id}",
            _token(superadmin),
            json={"role": UserRole.ADMIN.value},
            expected_detail_substring="cannot change your own role",
        )

        db.refresh(superadmin)
        assert superadmin.role == UserRole.SUPERADMIN

    def test_resending_same_role_is_allowed(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        admin = _make_user(db, UserRole.ADMIN, tenant_a.id)

        response = client.patch(
            f"/api/v1/users/{admin.id}",
            headers=_auth(admin),
            json={"role": UserRole.ADMIN.value, "full_name": "Same Role"},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["role"] == UserRole.ADMIN.value
        assert body["full_name"] == "Same Role"

    def test_updating_other_fields_on_self_is_allowed(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        admin = _make_user(db, UserRole.ADMIN, tenant_a.id)

        response = client.patch(
            f"/api/v1/users/{admin.id}",
            headers=_auth(admin),
            json={"full_name": "New Name"},
        )

        assert response.status_code == 200, response.text
        assert response.json()["full_name"] == "New Name"
        assert response.json()["role"] == UserRole.ADMIN.value

    def test_admin_can_change_another_users_role(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        admin = _make_user(db, UserRole.ADMIN, tenant_a.id)
        target = _make_user(db, UserRole.VIEWER, tenant_a.id)

        response = client.patch(
            f"/api/v1/users/{target.id}",
            headers=_auth(admin),
            json={"role": UserRole.OPERATOR.value},
        )

        assert response.status_code == 200, response.text
        assert response.json()["role"] == UserRole.OPERATOR.value
