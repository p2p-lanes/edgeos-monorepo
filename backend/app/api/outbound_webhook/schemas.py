from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator

PAYMENT_APPROVED = "payment.approved"
OutboundWebhookEventType = Literal["payment.approved"]
_WebhookName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
_WebhookURL = Annotated[
    SecretStr,
    Field(min_length=1, max_length=4096, json_schema_extra={"writeOnly": True}),
]
_EventTypes = Annotated[
    list[OutboundWebhookEventType], Field(min_length=1, max_length=1)
]


class OutboundWebhookCreate(BaseModel):
    popup_id: UUID | None = None
    name: _WebhookName
    url: _WebhookURL
    event_types: _EventTypes
    enabled: bool


class OutboundWebhookUpdate(BaseModel):
    popup_id: UUID | None = None
    name: _WebhookName | None = None
    url: _WebhookURL | None = None
    event_types: _EventTypes | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def reject_null_updates(self) -> Self:
        for field in self.model_fields_set - {"popup_id"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class OutboundWebhookPublic(BaseModel):
    id: UUID
    popup_id: UUID | None
    popup_name: str | None
    name: str
    url_display: str
    event_types: list[OutboundWebhookEventType]
    enabled: bool
    created_at: datetime
    updated_at: datetime
    last_delivery_at: datetime | None
    last_delivery_status: str | None


class OutboundWebhookSecret(BaseModel):
    signing_secret: str


class OutboundWebhookCreated(OutboundWebhookPublic, OutboundWebhookSecret):
    pass


class OutboundWebhookTestResult(BaseModel):
    status_code: int | None
    ok: bool
    error: str | None = None
