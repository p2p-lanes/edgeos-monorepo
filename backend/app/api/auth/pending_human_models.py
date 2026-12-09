import uuid
from datetime import datetime

from pydantic import field_validator
from sqlalchemy import Index, text
from sqlalchemy.dialects.postgresql import UUID
from sqlmodel import Column, DateTime, Field, SQLModel

from app.utils.email import register_email_normalization


class PendingHumans(SQLModel, table=True):
    """Temporary table for humans during passwordless authentication."""

    __tablename__ = "pending_humans"
    __table_args__ = (
        Index(
            "uq_pending_humans_lower_email_tenant_id",
            text("lower(email)"),
            "tenant_id",
            unique=True,
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(
            UUID(as_uuid=True),
            primary_key=True,
        ),
    )

    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    email: str = Field(index=True, max_length=255)
    auth_code: str = Field(max_length=6)
    code_expiration: datetime = Field(index=True, sa_type=DateTime(timezone=True))
    attempts: int = Field(default=0)

    picture_url: str | None = Field(default=None, max_length=500)
    red_flag: bool = Field(default=False)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.lower().strip()


register_email_normalization(PendingHumans, "email")
