import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Index, text
from sqlalchemy.dialects.postgresql import UUID
from sqlmodel import Column, Field, Relationship

from app.api.user.schemas import UserBase
from app.utils.email import register_email_normalization

if TYPE_CHECKING:
    from app.api.tenant.models import Tenants


class Users(UserBase, table=True):
    __table_args__ = (
        # A backoffice email belongs to one active user across ALL tenants, so
        # login always resolves to a single account. Soft-deleted users do not
        # block reusing their email.
        Index(
            "uq_user_lower_email_active",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("deleted = false"),
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(
            UUID(as_uuid=True),
            primary_key=True,
        ),
    )
    tenant: Optional["Tenants"] = Relationship(back_populates="users")


register_email_normalization(Users, "email")
