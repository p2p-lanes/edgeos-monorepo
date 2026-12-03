import uuid
from datetime import UTC, datetime

from sqlalchemy import Index, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Column, DateTime, Field, SQLModel


class OutboundWebhook(SQLModel, table=True):
    __tablename__ = "outbound_webhooks"
    __table_args__ = (
        Index(
            "ix_outbound_webhooks_enabled_tenant_popup",
            "tenant_id",
            "popup_id",
            postgresql_where=text("enabled"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    tenant_id: uuid.UUID = Field(
        foreign_key="tenants.id", ondelete="CASCADE", index=True
    )
    popup_id: uuid.UUID | None = Field(
        default=None, foreign_key="popups.id", ondelete="CASCADE", index=True
    )
    name: str = Field(max_length=100)
    url_encrypted: str = Field(sa_type=Text)
    signing_secret_encrypted: str = Field(sa_type=Text)
    event_types: list[str] = Field(sa_column=Column(ARRAY(Text), nullable=False))
    enabled: bool = True
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=DateTime(timezone=True)
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=DateTime(timezone=True)
    )
    last_delivery_at: datetime | None = Field(
        default=None, sa_type=DateTime(timezone=True)
    )
    last_delivery_status: str | None = Field(default=None, max_length=32)
