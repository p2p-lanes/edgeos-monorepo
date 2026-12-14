from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlmodel import Session

from app.api.audit_log.actor import actor_from_user
from app.api.audit_log.constants import AuditAction, AuditEntityType
from app.api.audit_log.crud import audit_logs_crud
from app.api.event_settings.crud import event_settings_crud
from app.api.outbound_webhook import crud
from app.api.outbound_webhook.models import OutboundWebhook
from app.api.outbound_webhook.schemas import (
    OutboundWebhookCreate,
    OutboundWebhookCreated,
    OutboundWebhookPublic,
    OutboundWebhookSecret,
    OutboundWebhookTestResult,
    OutboundWebhookUpdate,
)
from app.api.shared.enums import UserRole
from app.core.concurrency import run_async
from app.core.dependencies.users import CurrentAdmin, TenantSession
from app.services.outbound_webhooks import WebhookTarget, deliver, test_order_details


class _RedactedRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # The normal 422 response echoes invalid input, and it can include
                # the entire body (with the write-only URL) on a cross-field error.
                raise RequestValidationError(
                    [
                        {key: error[key] for key in ("type", "loc", "msg")}
                        for error in exc.errors()
                    ]
                ) from None

        return handle


router = APIRouter(
    prefix="/outbound-webhooks", tags=["outbound-webhooks"], route_class=_RedactedRoute
)


def _admin_tenant_id(
    current_user: CurrentAdmin,
    _db: TenantSession,
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
) -> UUID:
    # TenantSession has already validated the header and tenant in both cases.
    if current_user.role == UserRole.SUPERADMIN:
        return UUID(str(x_tenant_id))
    assert current_user.tenant_id is not None
    return current_user.tenant_id


_AdminTenantId = Annotated[UUID, Depends(_admin_tenant_id)]


def _audit(
    db: Session, current_user: CurrentAdmin, row: OutboundWebhook, action: str
) -> None:
    audit_logs_crud.record(
        db,
        tenant_id=row.tenant_id,
        actor=actor_from_user(current_user),
        action=action,
        entity_type=AuditEntityType.OUTBOUND_WEBHOOK,
        entity_id=row.id,
        popup_id=row.popup_id,
    )
    db.commit()


@router.get("")
def list_outbound_webhooks(
    tenant_id: _AdminTenantId, db: TenantSession
) -> list[OutboundWebhookPublic]:
    return crud.list_webhooks(db, tenant_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_outbound_webhook(
    payload: OutboundWebhookCreate,
    tenant_id: _AdminTenantId,
    db: TenantSession,
    current_user: CurrentAdmin,
) -> OutboundWebhookCreated:
    row, public, secret = run_async(crud.create_webhook, db, tenant_id, payload)
    _audit(db, current_user, row, AuditAction.OUTBOUND_WEBHOOK_CREATED)
    return OutboundWebhookCreated(**public.model_dump(), signing_secret=secret)


@router.patch("/{webhook_id}")
def update_outbound_webhook(
    webhook_id: UUID,
    payload: OutboundWebhookUpdate,
    tenant_id: _AdminTenantId,
    db: TenantSession,
    current_user: CurrentAdmin,
) -> OutboundWebhookPublic:
    row = crud.get_webhook(db, tenant_id, webhook_id)
    public = run_async(crud.update_webhook, db, row, payload)
    _audit(db, current_user, row, AuditAction.OUTBOUND_WEBHOOK_UPDATED)
    return public


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_outbound_webhook(
    webhook_id: UUID,
    tenant_id: _AdminTenantId,
    db: TenantSession,
    current_user: CurrentAdmin,
) -> Response:
    row = crud.get_webhook(db, tenant_id, webhook_id)
    db.delete(row)
    _audit(db, current_user, row, AuditAction.OUTBOUND_WEBHOOK_DELETED)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{webhook_id}/rotate-secret")
def rotate_outbound_webhook_secret(
    webhook_id: UUID,
    tenant_id: _AdminTenantId,
    db: TenantSession,
    current_user: CurrentAdmin,
) -> OutboundWebhookSecret:
    row = crud.get_webhook(db, tenant_id, webhook_id)
    secret = crud.rotate_secret(row)
    _audit(db, current_user, row, AuditAction.OUTBOUND_WEBHOOK_SECRET_ROTATED)
    return OutboundWebhookSecret(signing_secret=secret)


@router.post("/{webhook_id}/test")
def test_outbound_webhook(
    webhook_id: UUID,
    tenant_id: _AdminTenantId,
    db: TenantSession,
) -> OutboundWebhookTestResult:
    row = crud.get_webhook(db, tenant_id, webhook_id)
    popup = crud.get_popup(db, tenant_id, row.popup_id)
    time_zone = (
        event_settings_crud.get_popup_timezone(db, popup.id)
        if popup is not None
        else "UTC"
    )
    target = WebhookTarget(
        row.id, row.tenant_id, row.url_encrypted, row.signing_secret_encrypted
    )
    text, data = test_order_details(popup, time_zone)
    # Do not hold a transaction open while waiting for the destination.
    db.rollback()
    result = run_async(deliver, target, text, data, test=True)
    assert result is not None  # TEST deliveries do not claim a payment.
    return result
