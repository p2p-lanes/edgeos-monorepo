"""A backoffice user email belongs to one active user across all tenants.

The rule is enforced by the partial unique index ``uq_user_lower_email_active``
(``lower(email)`` among non-deleted users), by the user endpoints (clean 409
before the insert, and on a lost race) and relied on by login.
"""

import uuid
from collections.abc import Generator
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete

from app.api.auth import crud as auth_crud
from app.api.shared.enums import UserRole
from app.api.tenant.models import Tenants
from app.api.user.crud import USER_EMAIL_TAKEN_DETAIL, users_crud
from app.api.user.models import Users
from app.core.security import create_access_token

USERS_URL = "/api/v1/users"


def _email(prefix: str = "unique") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@test.com"


def _auth(user: Users) -> dict[str, str]:
    token = create_access_token(subject=user.id, token_type="user")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def created(db: Session) -> Generator[list[uuid.UUID], None, None]:
    """Users a test inserts directly; removed afterwards."""
    ids: list[uuid.UUID] = []
    yield ids
    db.rollback()
    if ids:
        db.exec(delete(Users).where(col(Users.id).in_(ids)))
        db.commit()


def _insert(
    db: Session,
    created: list[uuid.UUID],
    email: str,
    tenant_id: uuid.UUID | None,
    *,
    role: UserRole = UserRole.VIEWER,
    deleted: bool = False,
) -> Users:
    user = Users(email=email, role=role, tenant_id=tenant_id, deleted=deleted)
    db.add(user)
    db.commit()
    db.refresh(user)
    created.append(user.id)
    return user


def _remove_by_email(db: Session, email: str) -> None:
    db.rollback()
    db.exec(delete(Users).where(col(Users.email) == email))
    db.commit()


# ---------------------------------------------------------------------------
# Database rule
# ---------------------------------------------------------------------------


def test_index_rejects_same_email_in_another_tenant(
    db: Session, created: list[uuid.UUID], tenant_a: Tenants, tenant_b: Tenants
) -> None:
    email = _email()
    _insert(db, created, email, tenant_a.id)

    db.add(Users(email=email.upper(), role=UserRole.VIEWER, tenant_id=tenant_b.id))
    with pytest.raises(IntegrityError) as exc_info:
        db.commit()
    db.rollback()
    assert "uq_user_lower_email_active" in str(exc_info.value)


def test_soft_deleted_email_can_be_reused(
    db: Session, created: list[uuid.UUID], tenant_a: Tenants, tenant_b: Tenants
) -> None:
    email = _email()
    _insert(db, created, email, tenant_a.id, deleted=True)
    reused = _insert(db, created, email, tenant_b.id)
    assert reused.deleted is False


# ---------------------------------------------------------------------------
# POST/PATCH /users
# ---------------------------------------------------------------------------


def test_create_user_with_email_from_another_tenant_returns_409(
    client: TestClient,
    db: Session,
    created: list[uuid.UUID],
    tenant_b: Tenants,
    admin_user_tenant_a: Users,
) -> None:
    email = _email()
    _insert(db, created, email, tenant_b.id)

    resp = client.post(
        USERS_URL,
        headers=_auth(admin_user_tenant_a),
        json={"email": email.upper(), "role": UserRole.VIEWER.value},
    )

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == USER_EMAIL_TAKEN_DETAIL


def test_create_user_reusing_a_soft_deleted_email_succeeds(
    client: TestClient,
    db: Session,
    created: list[uuid.UUID],
    tenant_b: Tenants,
    admin_user_tenant_a: Users,
) -> None:
    email = _email()
    _insert(db, created, email, tenant_b.id, deleted=True)

    try:
        resp = client.post(
            USERS_URL,
            headers=_auth(admin_user_tenant_a),
            json={"email": email, "role": UserRole.VIEWER.value},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["tenant_id"] == str(admin_user_tenant_a.tenant_id)
    finally:
        _remove_by_email(db, email)


def test_update_email_to_one_from_another_tenant_returns_409(
    client: TestClient,
    db: Session,
    created: list[uuid.UUID],
    tenant_a: Tenants,
    tenant_b: Tenants,
    admin_user_tenant_a: Users,
) -> None:
    taken = _email("taken")
    _insert(db, created, taken, tenant_b.id)
    target = _insert(db, created, _email("target"), tenant_a.id)

    resp = client.patch(
        f"{USERS_URL}/{target.id}",
        headers=_auth(admin_user_tenant_a),
        json={"email": taken},
    )

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == USER_EMAIL_TAKEN_DETAIL
    db.refresh(target)
    assert target.email != taken


def test_create_user_losing_the_race_returns_409(
    client: TestClient,
    db: Session,
    created: list[uuid.UUID],
    tenant_b: Tenants,
    admin_user_tenant_a: Users,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pre-check passes but the index catches the concurrent insert."""
    email = _email("race")
    _insert(db, created, email, tenant_b.id)
    monkeypatch.setattr(users_crud, "ensure_email_available", lambda *a, **k: None)

    resp = client.post(
        USERS_URL,
        headers=_auth(admin_user_tenant_a),
        json={"email": email, "role": UserRole.VIEWER.value},
    )

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == USER_EMAIL_TAKEN_DETAIL


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


def test_login_resolves_the_single_active_user(
    db: Session,
    created: list[uuid.UUID],
    tenant_a: Tenants,
    tenant_b: Tenants,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A soft-deleted account with the same email never wins the login."""
    email = _email("login")
    _insert(db, created, email, tenant_a.id, deleted=True)
    active = _insert(db, created, email, tenant_b.id, role=UserRole.ADMIN)

    async def _send(**_kwargs) -> bool:
        return True

    monkeypatch.setattr(auth_crud, "is_redis_available", lambda: False)
    monkeypatch.setattr(auth_crud, "check_rate_limit", lambda _identifier: None)
    monkeypatch.setattr(
        auth_crud,
        "get_email_service",
        lambda: SimpleNamespace(send_login_code_user=_send),
    )

    for _ in range(3):
        auth_crud.login_user(db, email.upper())
        db.refresh(active)
        assert active.auth_code is not None
        user = auth_crud.authenticate_user(db, email, active.auth_code)
        assert user.id == active.id
        assert user.tenant_id == tenant_b.id


def test_lookup_refuses_to_pick_between_duplicate_active_users(
    db: Session, tenant_a: Tenants, tenant_b: Tenants
) -> None:
    """Defensive path for a database missing the unique index."""
    email = _email("dup")
    db.exec(text("DROP INDEX uq_user_lower_email_active"))
    try:
        db.add(Users(email=email, role=UserRole.ADMIN, tenant_id=tenant_a.id))
        db.add(Users(email=email, role=UserRole.ADMIN, tenant_id=tenant_b.id))
        db.flush()

        with pytest.raises(HTTPException) as exc_info:
            users_crud.get_active_by_email(db, email)
        assert exc_info.value.status_code == 409
    finally:
        # Never committed: the index and the rows come back with the rollback.
        db.rollback()

    assert (
        db.exec(
            text(
                "SELECT 1 FROM pg_indexes WHERE indexname = 'uq_user_lower_email_active'"
            )
        ).first()
        is not None
    )
