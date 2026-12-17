import uuid

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.api.shared.crud import BaseCRUD
from app.api.shared.enums import UserRole
from app.api.user.models import Users
from app.api.user.schemas import UserCreate, UserUpdate
from app.core.dependencies.users import invalidate_user_cache
from app.core.logging import recipient_ref
from app.core.redis import auth_code_store
from app.utils.email import email_equals

# Unique index on lower(email) among non-deleted users: a backoffice email
# belongs to exactly one active user across every tenant.
USER_EMAIL_UNIQUE_INDEX = "uq_user_lower_email_active"

USER_EMAIL_TAKEN_DETAIL = "A user with this email already exists"


def is_user_email_conflict(exc: IntegrityError) -> bool:
    """True when ``exc`` was raised by the global user-email unique index."""
    diag = getattr(exc.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == USER_EMAIL_UNIQUE_INDEX


class UsersCRUD(BaseCRUD[Users, UserCreate, UserUpdate]):
    def __init__(self) -> None:
        super().__init__(Users)

    def get_by_email(
        self, session: Session, email: str, include_deleted: bool = False
    ) -> Users | None:
        if not include_deleted:
            return self.get_active_by_email(session, email)
        statement = (
            select(Users)
            .where(email_equals(Users.email, email))
            # Deterministic: the active user (if any) comes first.
            .order_by(col(Users.deleted).asc(), col(Users.id).asc())
        )
        return session.exec(statement).first()

    def get_active_by_email(self, session: Session, email: str) -> Users | None:
        """Return the single non-deleted user with this email, if any.

        The unique index guarantees at most one row. Should it ever be missing
        (e.g. a database restored without it), refuse to pick one arbitrarily:
        that would let a login land in the wrong tenant.
        """
        statement = (
            select(Users)
            .where(
                email_equals(Users.email, email),
                Users.deleted == False,  # noqa: E712
            )
            .limit(2)
        )
        users = list(session.exec(statement).all())
        if len(users) > 1:
            logger.error(
                "Several active users share the email {}; refusing to pick one",
                recipient_ref(email),
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is linked to more than one account. "
                "Please contact support.",
            )
        return users[0] if users else None

    def ensure_email_available(
        self,
        session: Session,
        email: str,
        *,
        exclude_user_id: uuid.UUID | None = None,
    ) -> None:
        """Raise 409 when an active user in any tenant already has this email."""
        existing = self.get_active_by_email(session, email)
        if existing is not None and existing.id != exclude_user_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=USER_EMAIL_TAKEN_DETAIL,
            )

    def find_filtered(
        self,
        session: Session,
        tenant_id: uuid.UUID | None = None,
        role: UserRole | None = None,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
        roles_in: list[UserRole] | None = None,
    ) -> tuple[list[Users], int]:
        """Find users with optional filters."""

        statement = select(Users).where(Users.deleted == False)  # noqa: E712

        if tenant_id is not None:
            statement = statement.where(Users.tenant_id == tenant_id)

        if role is not None:
            statement = statement.where(Users.role == role)

        if roles_in is not None:
            statement = statement.where(col(Users.role).in_(roles_in))

        # Apply text search if provided
        if search:
            search_term = f"%{search}%"
            statement = statement.where(
                or_(
                    col(Users.full_name).ilike(search_term),
                    col(Users.email).ilike(search_term),
                )
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        results = list(session.exec(statement.offset(skip).limit(limit)).all())
        return results, total

    def authenticate(self, session: Session, email: str, password: str) -> Users | None:
        admin = self.get_by_email(session, email)

        if admin is None:
            logger.debug(
                "Login attempt for non-existent email: {}", recipient_ref(email)
            )
            return None

        if admin.deleted:
            logger.debug("Login attempt for deleted user: {}", recipient_ref(email))
            return None

        return admin

    def create(
        self,
        session: Session,
        obj_in: UserCreate,
        *,
        commit: bool = True,
    ) -> Users:
        admin = Users(
            email=obj_in.email,
            full_name=obj_in.full_name,
            role=obj_in.role,
            tenant_id=obj_in.tenant_id,
        )

        session.add(admin)
        if not commit:
            # The caller commits (e.g. together with its audit entry).
            session.flush()
            return admin
        session.commit()
        session.refresh(admin)

        return admin

    def update(
        self,
        session: Session,
        db_obj: Users,
        obj_in: UserUpdate,
        *,
        commit: bool = True,
    ) -> Users:
        update_data = obj_in.model_dump(exclude_unset=True)

        for field, value in update_data.items():
            setattr(db_obj, field, value)

        session.add(db_obj)
        if not commit:
            # The caller commits, then invalidates the user cache.
            session.flush()
            return db_obj
        session.commit()
        session.refresh(db_obj)

        # Invalidate cache so next request gets fresh data
        invalidate_user_cache(db_obj.id)

        return db_obj

    def mark_deleted(self, session: Session, db_obj: Users) -> None:
        """Stage a user soft-delete and immediately revoke cached authentication."""
        db_obj.deleted = True
        db_obj.auth_code = None
        db_obj.code_expiration = None
        db_obj.auth_attempts = 0
        session.add(db_obj)

        # Security state outside the transaction must be invalidated immediately.
        invalidate_user_cache(db_obj.id)

    def soft_delete_for_tenant(
        self, session: Session, tenant_id: uuid.UUID
    ) -> list[Users]:
        """Stage soft-deletion of every active user owned by a tenant.

        The caller owns the transaction so the users and tenant can be committed
        together.
        """
        users = list(
            session.exec(
                select(Users).where(
                    Users.tenant_id == tenant_id,
                    Users.deleted == False,  # noqa: E712
                )
            ).all()
        )
        for user in users:
            self.mark_deleted(session, user)
        auth_code_store.delete_user_codes(user.id for user in users)
        return users

    def soft_delete(
        self, session: Session, db_obj: Users, *, commit: bool = True
    ) -> Users:
        self.mark_deleted(session, db_obj)
        auth_code_store.delete_user_code(db_obj.id)
        if not commit:
            session.flush()
            return db_obj
        session.commit()
        session.refresh(db_obj)
        return db_obj


users_crud = UsersCRUD()
