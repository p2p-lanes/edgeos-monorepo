from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_
from sqlmodel import Session, col, select

from app.api.outbound_webhook.models import OutboundWebhook
from app.api.outbound_webhook.schemas import (
    OutboundWebhookCreate,
    OutboundWebhookPublic,
    OutboundWebhookUpdate,
)
from app.api.popup.models import Popups
from app.services.webhook_destinations import (
    InvalidWebhookDestination,
    masked_url,
    resolve_destination,
)
from app.utils.encryption import decrypt, encrypt


def list_webhooks(db: Session, tenant_id: UUID) -> list[OutboundWebhookPublic]:
    rows = db.exec(
        select(OutboundWebhook, Popups.name)
        .outerjoin(
            Popups,
            and_(
                Popups.id == OutboundWebhook.popup_id,
                Popups.tenant_id == OutboundWebhook.tenant_id,
            ),
        )
        .where(OutboundWebhook.tenant_id == tenant_id)
        .order_by(col(OutboundWebhook.created_at).desc(), col(OutboundWebhook.id))
    ).all()
    return [public_webhook(row, name) for row, name in rows]


def get_webhook(db: Session, tenant_id: UUID, webhook_id: UUID) -> OutboundWebhook:
    row = db.exec(
        select(OutboundWebhook).where(
            OutboundWebhook.id == webhook_id, OutboundWebhook.tenant_id == tenant_id
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return row


def get_popup(db: Session, tenant_id: UUID, popup_id: UUID | None) -> Popups | None:
    if popup_id is None:
        return None
    popup = db.exec(
        select(Popups).where(Popups.id == popup_id, Popups.tenant_id == tenant_id)
    ).one_or_none()
    if popup is None:
        raise HTTPException(status_code=404, detail="Gathering not found")
    return popup


def public_webhook(
    row: OutboundWebhook, popup_name: str | None
) -> OutboundWebhookPublic:
    return OutboundWebhookPublic.model_validate(
        {
            "id": row.id,
            "popup_id": row.popup_id,
            "popup_name": popup_name,
            "name": row.name,
            "url_display": masked_url(decrypt(row.url_encrypted)),
            "event_types": row.event_types,
            "enabled": row.enabled,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "last_delivery_at": row.last_delivery_at,
            "last_delivery_status": row.last_delivery_status,
        }
    )


async def _encrypted_url(raw_url: str) -> str:
    try:
        url, _ = await resolve_destination(raw_url)
    except InvalidWebhookDestination as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return encrypt(str(url))


async def create_webhook(
    db: Session, tenant_id: UUID, payload: OutboundWebhookCreate
) -> tuple[OutboundWebhook, OutboundWebhookPublic, str]:
    url_encrypted = await _encrypted_url(payload.url.get_secret_value())
    popup = get_popup(db, tenant_id, payload.popup_id)
    secret = token_urlsafe(32)
    row = OutboundWebhook(
        tenant_id=tenant_id,
        popup_id=payload.popup_id,
        name=payload.name,
        url_encrypted=url_encrypted,
        signing_secret_encrypted=encrypt(secret),
        event_types=list(payload.event_types),
        enabled=payload.enabled,
    )
    db.add(row)
    return row, public_webhook(row, popup.name if popup is not None else None), secret


async def update_webhook(
    db: Session, row: OutboundWebhook, payload: OutboundWebhookUpdate
) -> OutboundWebhookPublic:
    changes = payload.model_dump(exclude_unset=True, exclude={"url"})
    popup = get_popup(db, row.tenant_id, changes.get("popup_id", row.popup_id))
    if payload.url is not None:
        changes["url_encrypted"] = await _encrypted_url(payload.url.get_secret_value())
    if changes:
        row.sqlmodel_update(changes)
        row.updated_at = datetime.now(UTC)
    return public_webhook(row, popup.name if popup is not None else None)


def rotate_secret(row: OutboundWebhook) -> str:
    secret = token_urlsafe(32)
    row.signing_secret_encrypted = encrypt(secret)
    row.updated_at = datetime.now(UTC)
    return secret
