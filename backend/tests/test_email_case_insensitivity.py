"""Emails identify people case-insensitively.

Before this was enforced, a buyer typing "Ana@Example.com" at an open checkout
got a second Human next to the "ana@example.com" one created by their portal
login, splitting their payments, attendees and carts across two records. These
tests pin the three layers that now prevent it: writes are normalized at the
ORM, lookups compare ``lower(email)``, and the database rejects a second
spelling of the same address.
"""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.api.auth import crud as auth_crud
from app.api.auth.pending_human_models import PendingHumans
from app.api.auth.schemas import HumanAuth
from app.api.human.crud import humans_crud
from app.api.human.models import Humans
from app.api.shared.enums import UserRole
from app.api.tenant.models import Tenants
from app.api.user.crud import users_crud
from app.api.user.models import Users
from app.utils.email import normalize_email


def _unique_email(prefix: str = "Case") -> str:
    """A mixed-case address so every test exercises the normalization."""
    return f"{prefix}.{uuid.uuid4().hex[:10]}@Example.COM"


def _cleanup_humans(db: Session, tenant_id: uuid.UUID, email: str) -> None:
    db.rollback()
    for human in db.exec(
        select(Humans).where(
            Humans.tenant_id == tenant_id, Humans.email == normalize_email(email)
        )
    ):
        db.delete(human)
    db.commit()


def test_normalize_email_strips_and_lowercases() -> None:
    assert normalize_email("  Ana.Perez@Example.COM \n") == "ana.perez@example.com"
    assert normalize_email(None) is None


def test_human_row_built_directly_is_stored_normalized(
    db: Session, tenant_a: Tenants
) -> None:
    """SQLModel skips schema validators on table models; the ORM hook must not."""
    email = _unique_email()
    human = Humans(tenant_id=tenant_a.id, email=f"  {email} ")
    db.add(human)
    db.commit()
    db.refresh(human)
    try:
        assert human.email == normalize_email(email)

        human.email = email.upper()
        db.add(human)
        db.commit()
        db.refresh(human)
        assert human.email == normalize_email(email)
    finally:
        _cleanup_humans(db, tenant_a.id, email)


def test_find_or_create_reuses_human_regardless_of_case(
    db: Session, tenant_a: Tenants
) -> None:
    """The open-checkout buyer path: a new spelling must not spawn a new human."""
    email = _unique_email()
    try:
        first = humans_crud.find_or_create(
            db, email=normalize_email(email), tenant_id=tenant_a.id
        )
        again = humans_crud.find_or_create(
            db, email=f" {email.upper()} ", tenant_id=tenant_a.id
        )
        batch = humans_crud.get_or_create_by_email(
            db, email=email, tenant_id=tenant_a.id
        )
        db.commit()

        assert again.id == first.id
        assert batch.id == first.id
        assert humans_crud.get_by_email(db, email.upper(), tenant_a.id).id == first.id
    finally:
        _cleanup_humans(db, tenant_a.id, email)


def test_new_human_created_by_find_or_create_is_normalized(
    db: Session, tenant_a: Tenants
) -> None:
    email = _unique_email()
    try:
        human = humans_crud.find_or_create(db, email=email, tenant_id=tenant_a.id)
        assert human.email == normalize_email(email)
    finally:
        _cleanup_humans(db, tenant_a.id, email)


def test_database_rejects_second_spelling_of_human_email(
    db: Session, tenant_a: Tenants
) -> None:
    """Raw SQL bypasses the ORM hook; the lower(email) unique index still holds."""
    email = _unique_email()
    insert = text(
        "INSERT INTO humans (id, tenant_id, email, auth_attempts, rating, "
        "public_profile_enabled) VALUES (:id, :tenant, :email, 0, 'unrated', false)"
    )
    try:
        db.execute(
            insert,
            {"id": uuid.uuid4(), "tenant": tenant_a.id, "email": email.lower()},
        )
        db.commit()
        with pytest.raises(IntegrityError, match="uq_humans_lower_email_tenant_id"):
            db.execute(
                insert,
                {"id": uuid.uuid4(), "tenant": tenant_a.id, "email": email.upper()},
            )
            db.flush()
    finally:
        _cleanup_humans(db, tenant_a.id, email)


def test_same_email_is_still_allowed_in_another_tenant(
    db: Session, tenant_a: Tenants, tenant_b: Tenants
) -> None:
    email = _unique_email()
    try:
        in_a = humans_crud.find_or_create(db, email=email, tenant_id=tenant_a.id)
        in_b = humans_crud.find_or_create(
            db, email=email.upper(), tenant_id=tenant_b.id
        )
        assert in_a.id != in_b.id
    finally:
        _cleanup_humans(db, tenant_a.id, email)
        _cleanup_humans(db, tenant_b.id, email)


def test_user_lookup_is_case_insensitive(db: Session, tenant_a: Tenants) -> None:
    email = _unique_email("Admin")
    user = Users(email=email, role=UserRole.ADMIN, tenant_id=tenant_a.id)
    db.add(user)
    db.commit()
    db.refresh(user)
    try:
        assert user.email == normalize_email(email)
        found = users_crud.get_by_email(db, email.upper())
        assert found is not None and found.id == user.id
    finally:
        db.rollback()
        db.delete(user)
        db.commit()


def test_portal_login_with_other_casing_targets_existing_human(
    db: Session, tenant_a: Tenants, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Login must send the code to the existing human, not open a pending signup."""
    email = _unique_email("Login")
    human = humans_crud.find_or_create(db, email=email, tenant_id=tenant_a.id)
    sent_to: list[str] = []

    async def _send(**kwargs) -> bool:
        sent_to.append(kwargs["to"])
        return True

    monkeypatch.setattr(auth_crud, "is_redis_available", lambda: False)
    monkeypatch.setattr(
        auth_crud,
        "get_email_service",
        lambda: SimpleNamespace(send_login_code_human=_send),
    )
    try:
        # Bypass HumanAuth's validator to model a caller that skips it.
        data = HumanAuth.model_construct(
            tenant_id=tenant_a.id, email=email.upper(), picture_url=None
        )
        asyncio.run(auth_crud.login_human(db, data))

        db.refresh(human)
        assert human.auth_code is not None
        assert sent_to == [human.email]
        pending = db.exec(
            select(PendingHumans).where(PendingHumans.tenant_id == tenant_a.id)
        ).all()
        assert all(p.email != normalize_email(email) for p in pending)
    finally:
        _cleanup_humans(db, tenant_a.id, email)
