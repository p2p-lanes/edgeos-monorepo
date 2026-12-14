import json
import re
import uuid
from collections.abc import Awaitable, Callable
from decimal import Decimal
from ipaddress import ip_address
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from app.api.attendee.models import AttendeeProducts
from app.api.audit_log.actor import actor_from_human
from app.api.audit_log.constants import AuditAction
from app.api.check_in.crud import get_last_scan_by_tickets
from app.api.payment.crud import payments_crud
from app.api.payment.form_responses import (
    FormResponseEdit,
    PaymentFormResponsesPublic,
    edit_responses,
    owned_payment,
    read_responses,
)
from app.api.payment.models import Payments, is_simplefi_plan
from app.api.payment.schemas import (
    ApplicationFeeCreate,
    PaymentCreate,
    PaymentFilter,
    PaymentPortalPublic,
    PaymentPreview,
    PaymentProductResponse,
    PaymentProductUnitResponse,
    PaymentPublic,
    PaymentSource,
    PaymentStatus,
    PaymentStatusCheck,
    PaymentType,
    PaymentUpdate,
    PendingReleaseAuthRequest,
    PendingReleaseResponse,
    SimpleFIInstallmentPlan,
    SimpleFIInstallmentPlanPayload,
    SimpleFIPaymentInfo,
    SimpleFIPaymentRequest,
    SimpleFIWebhookPayload,
    parse_payment_filters,
)
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.core.config import settings
from app.core.dependencies.users import (
    AdminOrApiKey_PaymentsRead,
    AdminOrApiKeySession_PaymentsRead,
    CurrentHuman,
    CurrentOperatorJwtOnly,
    HumanTenantSession,
    SessionDep,
    TenantSession,
    needs,
)
from app.core.redis import WebhookCache, WebhookClaim

# Email notification helpers live in app.services.payment_notifications to
# allow import by background jobs without creating a circular dependency with
# the web layer.  The names are re-exported here under their original private
# identifiers so existing call sites and test monkey-patches keep working.
from app.services.payment_notifications import (  # noqa: F401
    _build_payment_confirmed_context,
    _send_payment_confirmed_email,
    send_payment_approval_review_alert_best_effort,
)
from app.services.payment_notifications import (
    send_payment_confirmed_email_best_effort as _send_payment_confirmed_email_best_effort,
)

if TYPE_CHECKING:
    from app.api.human.models import Humans
    from app.api.popup.models import Popups

router = APIRouter(prefix="/payments", tags=["payments"])


@router.get(
    "/my/{payment_id}/form-responses",
    response_model=PaymentFormResponsesPublic,
    dependencies=[needs("portal:payments:read")],
)
async def get_my_form_responses(
    payment_id: uuid.UUID, db: HumanTenantSession, current_human: CurrentHuman
) -> PaymentFormResponsesPublic:
    return read_responses(
        db, owned_payment(db, payment_id, current_human.tenant_id, current_human.id)
    )


@router.patch(
    "/my/{payment_id}/form-responses",
    response_model=PaymentFormResponsesPublic,
    dependencies=[needs("portal:payments:write")],
)
async def edit_my_form_responses(
    payment_id: uuid.UUID,
    payload: FormResponseEdit,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentFormResponsesPublic:
    payment = owned_payment(
        db, payment_id, current_human.tenant_id, current_human.id, lock=True
    )
    return edit_responses(db, payment, current_human.id, payload)


@router.get("/{payment_id}/form-responses", response_model=PaymentFormResponsesPublic)
async def get_payment_form_responses(
    payment_id: uuid.UUID,
    db: AdminOrApiKeySession_PaymentsRead,
    _: AdminOrApiKey_PaymentsRead,
) -> PaymentFormResponsesPublic:
    payment = payments_crud.get(db, payment_id)
    if payment is None:
        raise HTTPException(404, "Payment not found")
    return read_responses(db, payment)


_META_BROWSER_ID_PATTERN = re.compile(r"^fb\.1\.\d{10,13}\.[A-Za-z0-9._-]{1,256}$")
_MAX_USER_AGENT_LENGTH = 512


def _payment_public_with_units(
    db: Session,
    payments: list[Payments],
    tenant_id: uuid.UUID,
    human_id: uuid.UUID,
) -> list[PaymentPublic]:
    """Expose operational units only for payments bought by this Human."""
    line_ids = [line.id for payment in payments for line in payment.products_snapshot]
    units_by_line: dict[uuid.UUID, list[PaymentProductUnitResponse]] = {
        line_id: [] for line_id in line_ids
    }
    buyer_line_ids = [
        line.id
        for payment in payments
        if payment.buyer_human_id == human_id
        for line in payment.products_snapshot
    ]
    if buyer_line_ids:
        units = db.exec(
            select(AttendeeProducts)
            .where(
                AttendeeProducts.tenant_id == tenant_id,
                AttendeeProducts.payment_product_id.in_(buyer_line_ids),  # type: ignore[union-attr]
            )
            .options(selectinload(AttendeeProducts.product))  # type: ignore[arg-type]
        ).all()
        last_scan_by_unit = get_last_scan_by_tickets(db, [unit.id for unit in units])
        for unit in units:
            units_by_line[unit.payment_product_id].append(  # type: ignore[index]
                PaymentProductUnitResponse(
                    id=unit.id,
                    attendee_id=unit.attendee_id,
                    check_in_code=unit.check_in_code,
                    active=unit.revoked_at is None,
                    requires_check_in=unit.product.requires_check_in,
                    last_scan_at=last_scan_by_unit.get(unit.id),
                )
            )

    return [
        PaymentPublic.model_validate(payment).model_copy(
            update={
                "products_snapshot": [
                    PaymentProductResponse.model_validate(line).model_copy(
                        update={"units": units_by_line[line.id]}
                    )
                    for line in payment.products_snapshot
                ]
            }
        )
        for payment in payments
    ]


def _normalize_payment_source(provider: str | None) -> str:
    """Normalize provider labels from SimpleFI to local payment sources."""
    if not provider:
        return "SimpleFI"

    normalized = provider.strip().lower()
    if normalized == "stripe":
        return "Stripe"
    if normalized in {"mercadopago", "mercado pago", "mercado_pago"}:
        return "MercadoPago"
    return provider.strip()


def _first_non_empty(*values: str | None) -> str | None:
    for value in values:
        if value:
            stripped = value.strip()
            if stripped:
                return stripped
    return None


def _sanitize_meta_browser_id(value: str | None) -> str | None:
    candidate = _first_non_empty(value)
    if candidate is None or len(candidate) > 512:
        return None
    if not _META_BROWSER_ID_PATTERN.fullmatch(candidate):
        return None
    return candidate


def _sanitize_client_ip(value: str | None) -> str | None:
    candidate = _first_non_empty(value)
    if candidate is None or len(candidate) > 128:
        return None
    try:
        return str(ip_address(candidate))
    except ValueError:
        return None


def _extract_client_ip(request: Request) -> str | None:
    direct_ip = _sanitize_client_ip(request.client.host if request.client else None)
    if direct_ip:
        return direct_ip

    forwarded_for = request.headers.get("X-Forwarded-For")
    if not forwarded_for or len(forwarded_for) > 512:
        return None
    return _sanitize_client_ip(forwarded_for.split(",", maxsplit=1)[0])


def _extract_meta_attribution(
    request: Request,
    *,
    fbc: str | None = None,
    fbp: str | None = None,
) -> dict[str, str | None]:
    user_agent = _first_non_empty(request.headers.get("User-Agent"))
    return {
        "fbc": _sanitize_meta_browser_id(
            _first_non_empty(request.cookies.get("_fbc"), fbc)
        ),
        "fbp": _sanitize_meta_browser_id(
            _first_non_empty(request.cookies.get("_fbp"), fbp)
        ),
        "client_ip": _extract_client_ip(request),
        "client_user_agent": user_agent[:_MAX_USER_AGENT_LENGTH]
        if user_agent
        else None,
    }


def _webhook_payment_external_id(raw_body: dict[str, Any]) -> str | None:
    event_type = raw_body.get("event_type")
    data = raw_body.get("data") if isinstance(raw_body.get("data"), dict) else {}

    if event_type in {
        "installment_plan_activated",
        "installment_plan_cancelled",
        "installment_plan_completed",
        "installment_plan_expired",
    }:
        entity_id = raw_body.get("entity_id")
        return entity_id if isinstance(entity_id, str) else None

    payment_request = data.get("payment_request")
    if not isinstance(payment_request, dict):
        return None

    installment_plan_id = payment_request.get("installment_plan_id")
    if isinstance(installment_plan_id, str) and installment_plan_id:
        return installment_plan_id

    payment_request_id = payment_request.get("id")
    return payment_request_id if isinstance(payment_request_id, str) else None


def _verify_simplefi_webhook_or_raise(
    raw_body: dict[str, Any],
    db: Session,
) -> Payments:
    from loguru import logger

    external_id = _webhook_payment_external_id(raw_body)
    if external_id is None:
        logger.warning("SimpleFI webhook missing verifiable payment identifier")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload",
        )

    payment = payments_crud.get_by_external_id(db, external_id)
    if payment is None:
        logger.warning(
            "SimpleFI webhook rejected: payment not found for external_id={}",
            external_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return payment


def _check_simplefi_signature_or_raise(
    request: Request,
    raw_payload: bytes,
    payment: Payments,
    event_type: object,
    db: Session,
) -> None:
    """Check ``X-SimpleFi-Signature`` with the public key of the payment's account.

    In "log" mode the result is only logged, so the rollout can confirm that
    every genuine notification validates before "enforce" rejects the rest.
    """
    from loguru import logger

    from app.api.payment.simplefi_verification import resolve_simplefi_credentials
    from app.services.simplefi.signature import (
        SIGNATURE_HEADER,
        SignatureCheck,
        verify_signature,
    )

    mode = settings.SIMPLEFI_WEBHOOK_SIGNATURE
    if mode == "off":
        return

    _, public_key = resolve_simplefi_credentials(db, payment)
    verification = verify_signature(
        body=raw_payload,
        header=request.headers.get(SIGNATURE_HEADER),
        public_key=public_key,
    )
    result = verification.result
    if result == SignatureCheck.VALID:
        # v2_index shows, during a key rotation, which of SimpleFI's
        # signatures the stored public key matched.
        logger.info(
            "SimpleFI webhook signature valid: payment_id={} event_type={} v2_index={}",
            payment.id,
            event_type,
            verification.v2_index,
        )
        return

    logger.warning(
        "SimpleFI webhook signature {}: payment_id={} event_type={} mode={}",
        result.value,
        payment.id,
        event_type,
        mode,
    )
    if mode == "enforce":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )


async def _provider_verified_webhook_body(
    raw_body: dict[str, Any],
    payment: Payments,
    db: Session,
) -> dict[str, Any]:
    """Rebuild the webhook body from SimpleFI's own records.

    Payment state is always taken from the provider record; the notification
    only says which resource changed. See ``app.api.payment.simplefi_verification``.
    """
    from loguru import logger
    from starlette.concurrency import run_in_threadpool

    from app.api.payment.simplefi_verification import (
        SimpleFIWebhookRejected,
        api_key_merchant_id,
        requires_provider_verification,
        resolve_simplefi_api_key,
        verified_webhook_body,
    )
    from app.services.simplefi import get_simplefi_client

    event_type = raw_body.get("event_type")
    if not requires_provider_verification(event_type):
        return raw_body

    api_key = resolve_simplefi_api_key(db, payment)
    if not api_key:
        logger.error(
            "SimpleFI webhook rejected: no API key to verify payment {}", payment.id
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to verify webhook",
        )

    try:
        return await run_in_threadpool(
            verified_webhook_body,
            raw_body,
            payment,
            get_simplefi_client(api_key),
            api_key_merchant_id(api_key),
        )
    except SimpleFIWebhookRejected as exc:
        logger.warning(
            "SimpleFI webhook rejected: payment_id={} event_type={} reason={}",
            payment.id,
            event_type,
            exc.reason,
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail="Unable to verify webhook",
        ) from None


def _extract_settlement_details(
    payload: SimpleFIWebhookPayload,
) -> tuple[str | None, Decimal | None, str]:
    """Extract settlement currency, rate, and visible source from a webhook."""
    payment_request = payload.data.payment_request
    settlement_currency = None
    settlement_rate = None

    if payload.data.new_payment is not None:
        settlement_currency = payload.data.new_payment.coin

    card_payment = payment_request.card_payment
    if card_payment is not None:
        settlement_currency = card_payment.coin or settlement_currency
        source = _normalize_payment_source(card_payment.provider)
    else:
        source = "SimpleFI"

    if settlement_currency:
        for transaction in payment_request.transactions:
            if transaction.coin == settlement_currency:
                settlement_rate = Decimal(str(transaction.price_details.rate))
                break

    return settlement_currency, settlement_rate, source


def _extract_charged_amount(
    payment_request: SimpleFIPaymentRequest,
) -> Decimal | None:
    """Total the buyer was actually charged, in the request's fiat currency.

    Same rule as every other approval path; see
    ``app.services.simplefi.amounts.payment_request_charged_amount``.
    """
    from app.services.simplefi.amounts import payment_request_charged_amount

    return payment_request_charged_amount(payment_request.model_dump())


def _plan_payment_source(plan: SimpleFIInstallmentPlan) -> str | None:
    """Settlement provider for an installment plan, from the activation payload.

    Subscription-charged installments never carry a card_payment object on
    their settlement webhooks, so activation is the only point where the
    rail/provider is visible. SimpleFi locks the payment method after the
    first charge, so the value stays accurate for the plan's lifetime.
    Returns None when the payload doesn't identify the rail (leave source
    untouched rather than guessing).
    """
    method = (plan.payment_method or "").upper()
    if method == "CRYPTO":
        return PaymentSource.CRYPTO.value
    if method == "CARD":
        if plan.stripe_subscription_id:
            return PaymentSource.STRIPE.value
        if plan.mercadopago_preapproval_id:
            return PaymentSource.MERCADOPAGO.value
    return None


def _installment_charged_amount(payment_request: SimpleFIPaymentRequest) -> Decimal:
    """Charged amount for a single installment's payment request.

    Card checkout installments carry the adjusted total in card_payment.price_details;
    subscription installments (Stripe / Mercado Pago) and crypto installments report
    the actually-debited amount directly in `amount_paid`.
    """
    card_payment = payment_request.card_payment
    if card_payment is not None and card_payment.price_details is not None:
        return Decimal(str(card_payment.price_details.final_amount))
    return Decimal(str(payment_request.amount_paid))


def _get_portal_owned_payment_or_404(
    db: HumanTenantSession,
    payment_id: uuid.UUID,
    current_human: CurrentHuman,
) -> Payments:
    payment = payments_crud.get_portal_owned_payment(db, payment_id, current_human.id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return payment


def _get_portal_payment_context_or_404(
    db: HumanTenantSession,
    payment_id: uuid.UUID,
    current_human: CurrentHuman,
) -> tuple[Payments, "Popups", "Humans | None"]:
    payment = _get_portal_owned_payment_or_404(db, payment_id, current_human)

    if payment.application is not None:
        popup = payment.application.popup
        human = payment.application.human
    else:
        popup = payment.popup
        human = next(
            (
                product_snapshot.attendee.human
                for product_snapshot in payment.products_snapshot
                if product_snapshot.attendee is not None
                and product_snapshot.attendee.human_id == current_human.id
                and product_snapshot.attendee.human is not None
            ),
            None,
        )

    return payment, popup, human


def _require_application_id(application_id: uuid.UUID | None) -> uuid.UUID:
    if application_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Application id is required",
        )
    return application_id


def _lock_payment(db: Session, payment: Payments) -> None:
    """Reload ``payment`` under a row lock so concurrent writers serialize.

    Webhook deliveries (duplicates, installment/activation/completion events
    for the same plan) and portal-return confirmation can race on the same
    payment. Every webhook handler locks the row before reading its status or
    recorded installments, which makes the database the source of truth for
    idempotency: the status transition, the installment count and the
    confirmation email each happen exactly once.
    """
    db.refresh(payment, with_for_update=True)


# Local states from which a provider approval is not applied automatically.
_CLOSED_PAYMENT_STATUSES = frozenset(
    {
        PaymentStatus.EXPIRED.value,
        PaymentStatus.CANCELLED.value,
        PaymentStatus.REJECTED.value,
    }
)


async def _record_approval_on_closed_payment(
    db: Session,
    payment: Payments,
    *,
    event_type: str,
    external_payment_id: str,
    amount_charged: Decimal | None,
) -> dict:
    """Record a provider approval that arrived after the payment was closed.

    The payment is not approved automatically: its stock, coupon and credit
    holds were already released when it was closed. The event is logged and
    stored as an audit entry so an admin can resolve it. Recording is
    idempotent per provider charge, so retries do not duplicate the entry.
    Platform superadmins get an email alert once, when the entry is first
    created; the alert is best-effort and sent after the commit.
    Must be called with the payment row locked.
    """
    from datetime import UTC, datetime

    from loguru import logger

    from app.api.audit_log.actor import actor_from_system
    from app.api.audit_log.constants import AuditEntityType
    from app.api.audit_log.crud import audit_logs_crud
    from app.api.audit_log.models import AuditLog

    logger.error(
        "SimpleFI approved a charge for payment {} which is '{}' locally; "
        "not approving automatically, manual review required "
        "(event_type={} external_payment_id={})",
        payment.id,
        payment.status,
        event_type,
        external_payment_id,
    )

    already_recorded = db.exec(
        select(AuditLog.id).where(
            AuditLog.tenant_id == payment.tenant_id,
            AuditLog.action == AuditAction.PAYMENT_APPROVAL_NEEDS_REVIEW,
            AuditLog.entity_id == payment.id,
            col(AuditLog.details)["external_payment_id"].astext == external_payment_id,
        )
    ).first()
    created = already_recorded is None
    occurred_at = datetime.now(UTC)
    amount = str(amount_charged) if amount_charged is not None else None
    if created:
        audit_logs_crud.record(
            db,
            tenant_id=payment.tenant_id,
            actor=actor_from_system(),
            action=AuditAction.PAYMENT_APPROVAL_NEEDS_REVIEW,
            entity_type=AuditEntityType.PAYMENT,
            entity_id=payment.id,
            entity_label=payment.external_id,
            popup_id=payment.popup_id,
            details={
                "payment_status": payment.status,
                "provider": "SimpleFI",
                "event_type": event_type,
                "external_payment_id": external_payment_id,
                "amount_charged": amount,
                "currency": payment.currency,
            },
        )
    db.commit()

    if created:
        await send_payment_approval_review_alert_best_effort(
            db,
            payment,
            provider="SimpleFI",
            event_type=event_type,
            external_payment_id=external_payment_id,
            amount=amount,
            occurred_at=occurred_at,
        )
    return {"message": "Payment approval requires manual review"}


def _stage_provider_closure_audit(
    db: Session,
    payment: Payments,
    *,
    action: str,
    event_type: str,
    external_id: str,
    provider_status: str | None,
) -> None:
    """Stage an audit entry for a payment the provider closed via webhook.

    Staged in the caller's transaction (no commit) so the entry lands together
    with the status change it describes. A payment is closed by the provider
    at most once, so the entry is idempotent per (tenant, action, payment):
    retried deliveries never duplicate it. Must be called with the payment row
    locked and before its status changes, so ``previous_status`` is accurate.
    """
    from app.api.audit_log.actor import actor_from_system
    from app.api.audit_log.constants import AuditEntityType
    from app.api.audit_log.crud import audit_logs_crud
    from app.api.audit_log.models import AuditLog

    already_recorded = db.exec(
        select(AuditLog.id).where(
            AuditLog.tenant_id == payment.tenant_id,
            AuditLog.action == action,
            AuditLog.entity_id == payment.id,
        )
    ).first()
    if already_recorded is not None:
        return

    details: dict[str, object] = {
        "previous_status": payment.status,
        "provider": "SimpleFI",
        "event_type": event_type,
        "external_id": external_id,
        "provider_status": provider_status,
    }
    if is_simplefi_plan(payment):
        details["installments_paid"] = payment.installments_paid
        details["installments_total"] = payment.installments_total

    audit_logs_crud.record(
        db,
        tenant_id=payment.tenant_id,
        actor=actor_from_system(),
        action=action,
        entity_type=AuditEntityType.PAYMENT,
        entity_id=payment.id,
        entity_label=payment.external_id,
        popup_id=payment.popup_id,
        details=details,
    )


def _recorded_installments_count(payment: Payments) -> int:
    return len(getattr(payment, "installments", None) or [])


def _synced_installments_paid(payment: Payments, reported_paid: int | None) -> int:
    """Counter value for plan-level events (activation / completion).

    ``installments_paid`` must track the recorded ``payment_installments``
    rows regardless of event order. Plan-level events never lower the counter
    and never push it past the recorded rows; SimpleFI's
    ``paid_installments_count`` is only used while no installment row exists
    yet (the installment webhook then converges via ``max``).
    """
    current = payment.installments_paid or 0
    recorded = _recorded_installments_count(payment)
    if recorded:
        return max(current, recorded)
    return max(current, reported_paid or 0)


def _require_external_id(external_id: str | None) -> str:
    if external_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )
    return external_id


@router.get("", response_model=ListModel[PaymentPublic])
def list_payments(
    db: AdminOrApiKeySession_PaymentsRead,
    _: AdminOrApiKey_PaymentsRead,
    popup_id: uuid.UUID | None = None,
    application_id: uuid.UUID | None = None,
    external_id: str | None = None,
    payment_status: PaymentStatus | None = None,
    search: str | None = None,
    filters: str | None = None,
    sort_by: str | None = None,
    sort_order: Literal["asc", "desc"] = "desc",
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[PaymentPublic]:
    """List payments with optional filters (BO only).

    ``filters`` is a JSON filter group (only honored on the popup_id path):
    ``{"match": "all"|"any", "conditions": [{"field", "op", "value"}]}``.
    It is combined (AND) with the legacy payment_status/search params.
    """
    parsed_filters = parse_payment_filters(filters)
    if popup_id:
        payments, total = payments_crud.find_by_popup(
            db,
            popup_id=popup_id,
            skip=skip,
            limit=limit,
            status_filter=payment_status,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            filters=parsed_filters,
        )
    else:
        filters = PaymentFilter(
            application_id=application_id,
            external_id=external_id,
            status=payment_status,
        )
        payments, total = payments_crud.find_by_filter(
            db,
            filters=filters,
            skip=skip,
            limit=limit,
            sort_by=sort_by,
            sort_order=sort_order,
        )

    return ListModel[PaymentPublic](
        results=[PaymentPublic.model_validate(p) for p in payments],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/{payment_id}", response_model=PaymentPublic)
async def get_payment(
    payment_id: uuid.UUID,
    db: AdminOrApiKeySession_PaymentsRead,
    _: AdminOrApiKey_PaymentsRead,
) -> PaymentPublic:
    """Get a single payment (BO only)."""
    payment = payments_crud.get(db, payment_id)

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    return PaymentPublic.model_validate(payment)


@router.get(
    "/{payment_id}/invoice",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Payment invoice PDF",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def get_payment_invoice(
    payment_id: uuid.UUID,
    db: AdminOrApiKeySession_PaymentsRead,
    _: AdminOrApiKey_PaymentsRead,
) -> Response:
    """Download invoice PDF for a payment (BO only).

    Only available if the popup has invoice details configured.
    """
    from app.core.invoice import generate_invoice_pdf

    payment = payments_crud.get(db, payment_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Resolve popup + human. Direct-sale payments have no application.
    if payment.application_id is not None and payment.application is not None:
        popup = payment.application.popup
        human = payment.application.human
    else:
        popup = payment.popup
        human = None
        if payment.products_snapshot:
            attendee = payment.products_snapshot[0].attendee
            if attendee is not None:
                human = attendee.human

    if not (
        popup
        and popup.invoice_company_name
        and popup.invoice_company_address
        and popup.invoice_company_email
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not available for this event",
        )

    first_name = human.first_name if human else ""
    last_name = human.last_name if human else ""
    client_name = f"{first_name or ''} {last_name or ''}".strip() or "N/A"

    pdf_bytes = generate_invoice_pdf(
        payment=payment,
        client_name=client_name,
        invoice_company_name=popup.invoice_company_name,
        invoice_company_address=popup.invoice_company_address,
        invoice_company_email=popup.invoice_company_email,
        header_image_url=popup.image_url,
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="invoice-{payment_id}.pdf"',
        },
    )


@router.patch("/{payment_id}", response_model=PaymentPublic)
async def update_payment(
    payment_id: uuid.UUID,
    payment_in: PaymentUpdate,
    db: TenantSession,
    _current_user: CurrentOperatorJwtOnly,
) -> PaymentPublic:
    """Update a payment (BO only)."""

    payment = payments_crud.get(db, payment_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # If status is being updated, use the special method
    old_status = payment.status
    if payment_in.status:
        # Manual backoffice approval of an application-fee payment: route through
        # the shared handler so the application transitions out of PENDING_FEE and
        # credit is granted — identical to the SimpleFi webhook path.
        if (
            payment_in.status == PaymentStatus.APPROVED
            and old_status != PaymentStatus.APPROVED.value
        ):
            from app.api.payment.schemas import PaymentType

            if payment.payment_type == PaymentType.APPLICATION_FEE.value:
                await _handle_fee_payment_approved(db, payment, source="manual")
                return PaymentPublic.model_validate(payment)

        payment = payments_crud.update_status(db, payment_id, payment_in.status)
    else:
        payment = payments_crud.update(db, payment, payment_in)

    # Send email if payment was just approved
    if (
        payment_in.status == PaymentStatus.APPROVED
        and old_status != PaymentStatus.APPROVED.value
    ):
        await _send_payment_confirmed_email(payment, db_session=db)

    return PaymentPublic.model_validate(payment)


@router.post(
    "/my/application-fee",
    response_model=PaymentPortalPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Create application fee payment",
    dependencies=[needs("portal:applications:write")],
)
async def create_my_application_fee(
    fee_in: ApplicationFeeCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentPortalPublic:
    """Create an application fee payment for current human's application (Portal).

    The application must be in PENDING_FEE status. Returns PaymentPortalPublic with
    checkout URL to redirect the user to the payment provider.
    """
    from app.api.application.crud import applications_crud

    application = applications_crud.get(db, fee_in.application_id)
    if not application or application.human_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    from app.api.payment.fee_approval import (
        ApplicationFeeAlreadyPaidError,
        notify_fee_approval,
    )
    from app.api.popup.guards import ensure_popup_writable

    popup = application.popup
    ensure_popup_writable(popup)
    try:
        payment = payments_crud.create_fee_payment(db, application, popup)
    except ApplicationFeeAlreadyPaidError as exc:
        await notify_fee_approval(db, exc.result)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The application fee has already been paid",
        ) from None
    return PaymentPortalPublic.model_validate(payment)


@router.post(
    "/my/pending/release",
    response_model=PendingReleaseResponse,
    dependencies=[needs("portal:applications:write")],
    responses={
        409: {
            "description": (
                "Payment conflict. detail.code='previous_payment_completed' means the prior "
                "PENDING payment was concurrently approved — includes a redirect_url "
                "pointing to the buyer's passes page."
            ),
        },
        502: {
            "description": (
                "Payment provider error. detail.code='payment_cancel_failed' means the prior "
                "pending payment could not be cancelled. Checkout should proceed — "
                "creation-time supersede remains as a backstop."
            ),
        },
    },
)
async def release_my_pending_payment(
    request_in: PendingReleaseAuthRequest,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PendingReleaseResponse:
    """Opportunistically release a buyer's own prior PENDING payment on checkout return (authenticated).

    Called by the portal on checkout mount for authenticated buyers (portal flow and
    popup-mode direct sale) before coupon validation or stock display.
    This frees any coupon/stock/credit holds so the buyer can re-apply their own
    single-use coupon without a false-invalid error (the circularity fix).

    Proof: application_id ownership, verified against current_human.id.

    Response contract:
    - HTTP 200 {released: false}: no PENDING for this application, or flag disabled.
    - HTTP 200 {released: true}: PENDING payment cancelled, holds freed.
    - HTTP 404: application not found or not owned by current_human (enumeration-safe).
    - HTTP 409 previous_payment_completed: race lost — prior payment already approved.
    - HTTP 502 payment_cancel_failed: SimpleFi unreachable; creation-time backstop remains.
    """
    result = payments_crud.release_pending_authenticated(
        db,
        application_id=request_in.application_id,
        human_id=current_human.id,
    )
    return PendingReleaseResponse(released=result.released)


@router.get(
    "/my/popup/{popup_id}",
    response_model=ListModel[PaymentPortalPublic],
    summary="List your payments for a popup",
    dependencies=[needs("portal:payments:read")],
)
async def list_my_payments_by_popup(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    skip: Annotated[int, Query(ge=0, description="Number of payments to skip")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Max payments to return (max 100)")
    ] = 50,
) -> ListModel[PaymentPortalPublic]:
    """List all payments owned by the current Human for a specific popup (Portal).

    Ownership is resolved via dual-path predicate:
    - Application leg: payment.application.human_id == current_human.id
    - Direct-sale leg: payment_products.attendee.human_id == current_human.id

    Requires OTP-authenticated Human token. Empty result is valid (not 404).
    """
    payments, total = payments_crud.find_by_human_popup(
        db, human_id=current_human.id, popup_id=popup_id, skip=skip, limit=limit
    )
    results = _payment_public_with_units(
        db, payments, current_human.tenant_id, current_human.id
    )
    return ListModel[PaymentPortalPublic](
        results=results,
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get(
    "/my/latest",
    response_model=PaymentStatusCheck,
    dependencies=[needs("portal:payments:read")],
)
async def get_my_latest_payment(
    application_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentStatusCheck:
    """Get the latest payment status for an application owned by current human (Portal)."""
    from app.api.application.crud import applications_crud

    # Verify human owns this application
    application = applications_crud.get(db, application_id)
    if not application or application.human_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    payment = payments_crud.get_latest_by_application(db, application_id)
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No payments found for this application",
        )

    return PaymentStatusCheck(
        id=payment.id,
        status=PaymentStatus(payment.status),
    )


@router.get(
    "/my/{payment_id}/status",
    response_model=PaymentStatusCheck,
    dependencies=[needs("portal:payments:read")],
)
async def get_my_payment_status(
    payment_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentStatusCheck:
    """Get the current status for an owned payment (Portal)."""
    payment = _get_portal_owned_payment_or_404(db, payment_id, current_human)

    return PaymentStatusCheck(
        id=payment.id,
        status=PaymentStatus(payment.status),
    )


@router.post(
    "/my/{payment_id}/confirm",
    response_model=PaymentStatusCheck,
    dependencies=[needs("portal:payments:write")],
)
async def confirm_my_payment(
    payment_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentStatusCheck:
    """Confirm an owned one-shot pass or fee payment on Portal return, without cancelling it.

    Only a matching SimpleFI approved response can advance a pending payment.
    Fees go through the shared fee approval. Other local states and installment
    plans retain their existing handling.
    Provider failure leaves local state unchanged and is safe to retry.
    """
    from starlette.concurrency import run_in_threadpool

    from app.api.payment.simplefi_verification import resolve_simplefi_api_key
    from app.services.simplefi import get_simplefi_client

    payment = _get_portal_owned_payment_or_404(db, payment_id, current_human)
    if (
        payment.status == PaymentStatus.PENDING.value
        and payment.source == PaymentSource.SIMPLEFI.value
        and payment.payment_type
        in (PaymentType.PASS_PURCHASE.value, PaymentType.APPLICATION_FEE.value)
        and not is_simplefi_plan(payment)
        and payment.external_id
    ):
        api_key = resolve_simplefi_api_key(db, payment)
        if not api_key:
            raise HTTPException(status_code=502, detail="Unable to confirm payment")
        try:
            remote = await run_in_threadpool(
                get_simplefi_client(api_key).get_payment_request_status,
                payment.external_id,
            )
            if remote.id != payment.external_id:
                raise ValueError("Mismatched payment reference")
        except Exception:
            # Provider exceptions can contain credentials or private response data.
            raise HTTPException(
                status_code=502, detail="Unable to confirm payment"
            ) from None
        if remote.status.strip().lower() == PaymentStatus.APPROVED.value:
            # Recheck after the provider request; no network call holds this lock.
            db.refresh(payment, with_for_update=True)
            if payment.status == PaymentStatus.PENDING.value:
                if payment.payment_type == PaymentType.APPLICATION_FEE.value:
                    await _handle_fee_payment_approved(
                        db, payment, amount_charged=remote.amount_charged
                    )
                else:
                    payment = payments_crud.approve_payment(
                        db, payment.id, amount_charged=remote.amount_charged
                    )
                    await _send_payment_confirmed_email_best_effort(
                        payment, db_session=db
                    )
    return PaymentStatusCheck(id=payment.id, status=PaymentStatus(payment.status))


@router.get(
    "/my/{application_id}",
    response_model=ListModel[PaymentPortalPublic],
    dependencies=[needs("portal:payments:read")],
)
async def list_my_payments(
    application_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[PaymentPortalPublic]:
    """List payments for an application owned by current human (Portal)."""
    from app.api.application.crud import applications_crud

    # Verify human owns this application
    application = applications_crud.get(db, application_id)
    if not application or application.human_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    payments, total = payments_crud.find_by_application(
        db, application_id=application_id, skip=skip, limit=limit
    )

    return ListModel[PaymentPortalPublic](
        results=[PaymentPortalPublic.model_validate(p) for p in payments],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get(
    "/my/{payment_id}/invoice",
    dependencies=[needs("portal:payments:read")],
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Payment invoice PDF",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def get_my_invoice(
    payment_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> Response:
    """Download invoice PDF for a payment owned by current human (Portal).

    Only available if the popup has invoice details configured.
    """
    from app.core.invoice import generate_invoice_pdf

    payment, popup, human = _get_portal_payment_context_or_404(
        db,
        payment_id,
        current_human,
    )

    # Only generate invoice if popup has all invoice fields configured
    if not (
        popup
        and popup.invoice_company_name
        and popup.invoice_company_address
        and popup.invoice_company_email
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not available for this event",
        )

    first_name = human.first_name if human else ""
    last_name = human.last_name if human else ""
    client_name = f"{first_name or ''} {last_name or ''}".strip() or "N/A"

    pdf_bytes = generate_invoice_pdf(
        payment=payment,
        client_name=client_name,
        invoice_company_name=popup.invoice_company_name,
        invoice_company_address=popup.invoice_company_address,
        invoice_company_email=popup.invoice_company_email,
        header_image_url=popup.image_url,
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="invoice-{payment_id}.pdf"',
        },
    )


@router.post(
    "/my/preview",
    response_model=PaymentPreview,
    dependencies=[needs("portal:payments:read")],
)
async def preview_my_payment(
    payment_in: PaymentCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentPreview:
    """
    Preview a payment calculation without creating it (Portal).

    Returns the calculated amount with any applicable discounts.
    """
    from app.api.application.crud import applications_crud

    # Verify human owns this application
    application = applications_crud.get(
        db,
        _require_application_id(payment_in.application_id),
    )
    if not application or application.human_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    preview = payments_crud.preview_payment(db, payment_in)
    return preview


@router.post(
    "/my",
    response_model=PaymentPortalPublic,
    status_code=status.HTTP_201_CREATED,
    dependencies=[needs("portal:applications:write")],
    responses={
        409: {
            "description": (
                "Concurrent payment conflict. "
                "detail.code is one of: "
                "'concurrent_payment_in_progress' (another PENDING payment exists and could not be superseded) or "
                "'previous_payment_completed' (prior payment was completed — redirect_url points to the buyer's passes page)."
            ),
        },
        502: {
            "description": (
                "Payment provider error. "
                "detail.code='payment_cancel_failed' means the prior pending payment could not be cancelled. "
                "Retry the request."
            ),
        },
    },
)
async def create_my_payment(
    payment_in: PaymentCreate,
    request: Request,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PaymentPortalPublic:
    """
    Create a payment for current human's application (Portal).

    If the total is zero or negative (covered by credit), the products
    are immediately assigned and the payment is auto-approved.

    Otherwise, returns PaymentPortalPublic with checkout URL for external payment.
    """
    from app.api.application.crud import applications_crud

    # Verify human owns this application
    application = applications_crud.get(
        db,
        _require_application_id(payment_in.application_id),
    )
    if not application or application.human_id != current_human.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    from app.api.popup.guards import ensure_popup_writable

    ensure_popup_writable(application.popup)

    payment, _preview = payments_crud.create_payment(
        db,
        payment_in,
        attribution=_extract_meta_attribution(request)
        | {
            "ga_client_id": payment_in.ga_client_id,
            "ga_session_id": payment_in.ga_session_id,
        },
        actor=actor_from_human(current_human),
    )

    if payment.status == PaymentStatus.APPROVED.value:
        await _send_payment_confirmed_email_best_effort(payment, db_session=db)

    response = PaymentPortalPublic.model_validate(payment)
    if payment.status == PaymentStatus.APPROVED.value and not payment.edit_passes:
        response.redirect_url = payments_crud.resolve_application_payment_success_url(
            db,
            payment,
            application,
            locale=payment_in.locale,
            return_context=payment_in.return_context,
        )
    return response


@router.post("/direct", include_in_schema=False)
async def create_direct_payment_gone() -> None:
    """Legacy direct payment tombstone.

    Without this explicit POST handler, `/payments/{payment_id}` keeps the path
    shape reserved and Starlette returns 405 for POST /payments/direct.
    We want a hard 404 contract for the removed legacy surface.
    """
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Not Found",
    )


# SimpleFI webhook events EdgeOS processes; any other event is a 2xx no-op.
_SIMPLEFI_HANDLED_EVENT_TYPES = frozenset(
    {
        "new_payment",
        "new_card_payment",
        "payment_request_expired",
        "installment_plan_activated",
        "installment_plan_completed",
        "installment_plan_cancelled",
        "installment_plan_expired",
    }
)


@router.post("/webhook/simplefi", status_code=status.HTTP_200_OK)
async def simplefi_webhook(
    request: Request,
    db: SessionDep,
) -> dict:
    """
    Webhook endpoint for SimpleFI payment notifications.

    Routes by event_type to handle regular payments, installment payments,
    and installment plan lifecycle events.
    """
    from loguru import logger

    from app.core.redis import webhook_cache

    raw_payload = await request.body()
    try:
        raw_body = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload",
        ) from exc
    if not isinstance(raw_body, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook payload",
        )

    event_type = raw_body.get("event_type")
    logger.info(
        "SimpleFI webhook received: event_type={} entity_type={} entity_id={}",
        event_type,
        raw_body.get("entity_type"),
        raw_body.get("entity_id"),
    )

    # Events EdgeOS does not act on are acknowledged before verification: they
    # change nothing, so rejecting them would only make the provider retry a
    # no-op.
    if event_type not in _SIMPLEFI_HANDLED_EVENT_TYPES:
        logger.info("Unhandled event type: {}. Ignoring.", event_type)
        return {"message": f"Event type {event_type} not handled"}

    # Every abandoned checkout ends in an expired plan, including plans EdgeOS
    # holds no payment for. An expiry can never race the creation of its local
    # payment, so an unknown plan is acknowledged instead of retried.
    if event_type == "installment_plan_expired":
        plan_id = _webhook_payment_external_id(raw_body)
        if plan_id is None or payments_crud.get_by_external_id(db, plan_id) is None:
            logger.info(
                "SimpleFI installment_plan_expired for unknown plan {}. Ignoring.",
                plan_id,
            )
            return {"message": "Installment plan not found"}

    payment = _verify_simplefi_webhook_or_raise(raw_body, db)
    _check_simplefi_signature_or_raise(request, raw_payload, payment, event_type, db)
    raw_body = await _provider_verified_webhook_body(raw_body, payment, db)

    plan_handlers = {
        "installment_plan_completed": _handle_installment_plan_completed,
        "installment_plan_activated": _handle_installment_plan_activated,
        "installment_plan_cancelled": _handle_installment_plan_cancelled,
        "installment_plan_expired": _handle_installment_plan_expired,
    }
    if event_type in plan_handlers:
        plan_handler = plan_handlers[event_type]
        return await _process_webhook_once(
            f"simplefi:{event_type}:{raw_body.get('entity_id')}",
            lambda: plan_handler(raw_body, db),
            webhook_cache,
            db,
        )

    # Parse the full payload for payment events
    payload = SimpleFIWebhookPayload(**raw_body)
    fingerprint = f"simplefi:{event_type}:{payload.data.payment_request.id}"

    if event_type == "payment_request_expired":
        return await _process_webhook_once(
            fingerprint,
            lambda: _handle_payment_request_expired(payload, db),
            webhook_cache,
            db,
        )

    # Check if this is an installment payment
    if payload.data.payment_request.installment_plan_id:
        return await _process_webhook_once(
            fingerprint,
            lambda: _handle_installment_payment(payload, db),
            webhook_cache,
            db,
        )

    # Regular payment flow
    return await _process_webhook_once(
        fingerprint,
        lambda: _handle_regular_payment(payload, db),
        webhook_cache,
        db,
    )


async def _process_webhook_once(
    fingerprint: str,
    process: Callable[[], Awaitable[dict]],
    webhook_cache: WebhookCache,
    db: Session,
) -> dict:
    """Run a webhook handler under a short processing lock.

    The database is the source of truth for idempotency: every handler locks
    the payment row and no-ops when the event was already applied. The cache
    only avoids redundant work:

    - a delivery already committed successfully is acknowledged without work;
    - a delivery currently being processed elsewhere gets a 409 so the
      provider retries later;
    - if processing raises, the lock is released and nothing is marked as
      processed, so the provider's retry is processed again. Unexpected
      errors are returned as 503 (never 200) so the provider retries.

    The transaction is always ended before returning, so a payment row lock
    is never held while the response is sent.
    """
    from loguru import logger

    claim, token = webhook_cache.claim(fingerprint)
    if claim == WebhookClaim.DONE:
        logger.info(
            "Webhook already processed (fingerprint: {}). Skipping...", fingerprint
        )
        return {"message": "Webhook already processed"}
    if claim == WebhookClaim.IN_PROGRESS:
        logger.info(
            "Webhook in progress (fingerprint: {}). Asking to retry.", fingerprint
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Webhook is already being processed",
            headers={"Retry-After": "60"},
        )

    processed = False
    try:
        result = await process()
        processed = True
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "SimpleFI webhook processing failed (fingerprint: {})", fingerprint
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook processing failed",
        ) from exc
    finally:
        # End the transaction so no payment row lock outlives the handler
        # (handlers commit their own work; no-op paths only hold the lock).
        try:
            db.rollback()
        except Exception:
            logger.exception("Failed to end SimpleFI webhook transaction")
        if processed:
            webhook_cache.mark_done(fingerprint, token)
        else:
            webhook_cache.release(fingerprint, token)


async def _handle_regular_payment(
    payload: SimpleFIWebhookPayload,
    db: Session,
) -> dict:
    """Handle new_payment/new_card_payment for regular (non-installment) payments."""
    from loguru import logger

    payment_request_id = payload.data.payment_request.id
    event_type = payload.event_type

    logger.info(
        "SimpleFI regular payment webhook processing: payment_request_id={} event_type={} provider_status={}",
        payment_request_id,
        event_type,
        payload.data.payment_request.status,
    )

    payment = payments_crud.get_by_external_id(db, payment_request_id)
    if not payment:
        logger.warning("Payment not found for external_id: {}", payment_request_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Serialize with concurrent deliveries and portal-return confirmation so
    # the status read below is authoritative and the transition (and its
    # confirmation email) happens exactly once.
    _lock_payment(db, payment)

    payment_request_status = payload.data.payment_request.status

    logger.info(
        "SimpleFI payment matched local payment: payment_id={} external_id={} current_status={} provider_status={} payment_type={}",
        payment.id,
        payment.external_id,
        payment.status,
        payment_request_status,
        payment.payment_type,
    )

    if payment.status == payment_request_status:
        if payment_request_status == PaymentStatus.APPROVED.value:
            # Already approved, e.g. by portal-return confirmation or the
            # sweeper. Replays only reconcile: a missing amount_charged is
            # filled from the verified record and nothing is sent again.
            amount_charged = _extract_charged_amount(payload.data.payment_request)
            if payment.payment_type == PaymentType.APPLICATION_FEE.value:
                # Also repairs an application left in PENDING_FEE by an earlier
                # approval; a no-op (and no email) once it has moved on.
                await _handle_fee_payment_approved(
                    db, payment, amount_charged=amount_charged
                )
            else:
                # Fulfillment is idempotent; no confirmation email or Purchase
                # event is sent again.
                payments_crud.approve_payment(
                    db, payment.id, amount_charged=amount_charged
                )
        logger.info(
            "Payment status unchanged ({}). Skipping...", payment_request_status
        )
        return {"message": "Payment status unchanged"}

    if (
        payment_request_status == PaymentStatus.APPROVED.value
        and payment.status in _CLOSED_PAYMENT_STATUSES
    ):
        return await _record_approval_on_closed_payment(
            db,
            payment,
            event_type=event_type,
            external_payment_id=payment_request_id,
            amount_charged=_extract_charged_amount(payload.data.payment_request),
        )

    settlement_currency, settlement_rate, source = _extract_settlement_details(payload)

    if payment_request_status == "approved":
        amount_charged = _extract_charged_amount(payload.data.payment_request)

        if payment.payment_type == PaymentType.APPLICATION_FEE.value:
            await _handle_fee_payment_approved(
                db,
                payment,
                settlement_currency=settlement_currency,
                rate=settlement_rate,
                source=source,
                amount_charged=amount_charged,
            )
        else:
            payment = payments_crud.approve_payment(
                db,
                payment.id,
                settlement_currency=settlement_currency,
                rate=settlement_rate,
                source=source,
                amount_charged=amount_charged,
            )
            await _send_payment_confirmed_email_best_effort(payment, db_session=db)
        logger.info("Payment {} approved via SimpleFI webhook", payment.id)
    else:
        if payment.status == PaymentStatus.PENDING.value:
            _stage_provider_closure_audit(
                db,
                payment,
                action=AuditAction.PAYMENT_EXPIRED_BY_PROVIDER,
                event_type=event_type,
                external_id=payment_request_id,
                provider_status=payment_request_status,
            )
        payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)
        logger.info(
            "Payment {} marked as expired (status: {})",
            payment.id,
            payment_request_status,
        )

    return {"message": "Payment status updated successfully"}


async def _handle_payment_request_expired(
    payload: SimpleFIWebhookPayload,
    db: Session,
) -> dict:
    """Handle SimpleFI payment request expiration webhooks."""
    from loguru import logger

    payment_request_id = payload.data.payment_request.id

    payment = payments_crud.get_by_external_id(db, payment_request_id)
    if not payment:
        logger.warning(
            "Payment not found for expired external_id: {}", payment_request_id
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Read the status under the row lock so an approval racing this expiry is
    # never overwritten.
    _lock_payment(db, payment)

    if payment.status == PaymentStatus.APPROVED.value:
        logger.warning(
            "Ignoring expiration webhook for already-approved payment {}",
            payment.id,
        )
        return {"message": "Payment already approved"}

    # Extend early-return to cover all already-finalized statuses.
    # EXPIRED: duplicate webhook delivery — stock already restored on first fire.
    # CANCELLED / REJECTED: admin already finalized the payment via update_status
    # (which ran _restore_payment_stock at that time) — no second restore needed.
    # LEAST-clamp in restore helpers is a structural backstop, but we also guard
    # semantically here so we don't double-count the same expiry event.
    if payment.status in (
        PaymentStatus.EXPIRED.value,
        PaymentStatus.CANCELLED.value,
        PaymentStatus.REJECTED.value,
    ):
        logger.info(
            "Payment {} already finalized (status={}). Skipping expiry webhook.",
            payment.id,
            payment.status,
        )
        return {"message": "Payment status unchanged"}

    logger.info(
        "SimpleFI expiration webhook matched local payment: payment_id={} external_id={} current_status={} provider_status={}",
        payment.id,
        payment.external_id,
        payment.status,
        payload.data.payment_request.status,
    )

    # Delegate to update_status which runs _restore_payment_stock (guarded by
    # old_status == PENDING) before marking the payment EXPIRED.
    # Source of truth for per-product quantities: payment.products_snapshot
    # (PaymentProducts rows). SimpleFI's payload only carries payment_request.id.
    if payment.status == PaymentStatus.PENDING.value:
        _stage_provider_closure_audit(
            db,
            payment,
            action=AuditAction.PAYMENT_EXPIRED_BY_PROVIDER,
            event_type=payload.event_type,
            external_id=payment_request_id,
            provider_status=payload.data.payment_request.status,
        )
    payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)
    logger.info(
        "Payment {} marked as expired via SimpleFI webhook (external_id: {})",
        payment.id,
        payment_request_id,
    )
    return {"message": "Payment marked as expired"}


async def _handle_fee_payment_approved(
    db: Session,
    payment: Payments,
    *,
    settlement_currency: str | None = None,
    rate: Decimal | None = None,
    source: str = "SimpleFI",
    amount_charged: Decimal | None = None,
) -> None:
    """Approve an application fee payment through the shared fee approval.

    Moves the application out of PENDING_FEE and sends its status email only
    on the real transition; see ``app.api.payment.fee_approval``.
    """
    from app.api.payment.fee_approval import approve_fee_payment

    await approve_fee_payment(
        db,
        payment.id,
        settlement_currency=settlement_currency,
        rate=rate,
        source=source,
        amount_charged=amount_charged,
    )
    db.refresh(payment)


async def _handle_installment_payment(
    payload: SimpleFIWebhookPayload,
    db: Session,
) -> dict:
    """Handle new_payment/new_card_payment for installment plans."""
    from datetime import UTC, datetime

    from loguru import logger

    from app.api.payment.models import PaymentInstallments

    payment_request = payload.data.payment_request
    installment_plan_id = payment_request.installment_plan_id
    new_payment = payload.data.new_payment
    payment_request_id = payment_request.id

    logger.info(
        "Installment payment: plan_id={}, payment_request_id={}",
        installment_plan_id,
        payment_request_id,
    )

    # Look up Payment by installment_plan_id (stored in external_id)
    payment = payments_crud.get_by_external_id(
        db,
        _require_external_id(installment_plan_id),
    )
    if not payment:
        logger.warning("Payment not found for installment plan {}", installment_plan_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Serialize with other installment/plan events for this payment so the
    # row count below is authoritative.
    _lock_payment(db, payment)

    # Idempotency: if we already inserted an installment row for this
    # payment_request_id, skip — don't double-count. The webhook cache only
    # avoids redundant work; this check (under the row lock) is authoritative.
    recorded_installments = list(payment.installments or [])
    existing = next(
        (
            i
            for i in recorded_installments
            if i.external_payment_id == payment_request_id
        ),
        None,
    )
    if existing is not None:
        logger.info(
            "Installment payment_request_id={} already recorded as installment #{} for payment {}; skipping",
            payment_request_id,
            existing.installment_number,
            payment.id,
        )
        return {"message": "Installment payment already recorded"}

    if payment.status in _CLOSED_PAYMENT_STATUSES:
        return await _record_approval_on_closed_payment(
            db,
            payment,
            event_type=payload.event_type,
            external_payment_id=payment_request_id,
            amount_charged=_installment_charged_amount(payment_request),
        )

    # Extract payment details
    settlement_currency, settlement_rate, source = _extract_settlement_details(payload)

    # Subscription-charged installments carry no card_payment object, so the
    # extracted source falls back to the residual "SimpleFI". If activation
    # already recorded the plan's provider (Stripe/MercadoPago/Crypto), keep
    # it — never downgrade to the residual. Webhook ordering isn't guaranteed.
    if payment.source and payment.source != PaymentSource.SIMPLEFI.value:
        source = payment.source

    if isinstance(new_payment, SimpleFIPaymentInfo):
        amount = Decimal(str(new_payment.amount))
        currency = new_payment.coin
        paid_at = new_payment.paid_at
    else:
        amount = Decimal(str(payment_request.amount_paid))
        currency = new_payment.coin if new_payment else "USD"
        paid_at = datetime.now(UTC)

    # "First installment" is decided by the recorded rows, not by the counter:
    # activation/completion may already have synced installments_paid from
    # SimpleFI's plan before this installment's own webhook arrives.
    is_first_installment = not recorded_installments
    installment_number = len(recorded_installments) + 1
    installment = PaymentInstallments(
        tenant_id=payment.tenant_id,
        payment_id=payment.id,
        external_payment_id=payment_request_id,
        installment_number=installment_number,
        amount=amount,
        currency=currency,
        paid_at=paid_at,
    )
    db.add(installment)
    try:
        db.flush()
    except IntegrityError:
        # UNIQUE (payment_id, external_payment_id): a concurrent delivery
        # already recorded this installment. Idempotent no-op.
        db.rollback()
        logger.info(
            "Installment payment_request_id={} already recorded for payment {} (unique constraint); skipping",
            payment_request_id,
            payment.id,
        )
        return {"message": "Installment payment already recorded"}

    # Accumulate the fiat total actually charged across installments. Uses the
    # payment request's charged amount, not the raw installment row amount —
    # the row may be denominated in the paying coin rather than fiat.
    payment.amount_charged = (
        payment.amount_charged or Decimal("0")
    ) + _installment_charged_amount(payment_request)

    # Count = recorded rows. ``max`` keeps this idempotent and never lowers a
    # value another event already synced.
    payment.installments_paid = max(payment.installments_paid or 0, installment_number)

    # First installment: approve payment to assign products
    payment_approved = False
    if is_first_installment and payment.status != PaymentStatus.APPROVED.value:
        payment = payments_crud.approve_payment(
            db,
            payment.id,
            settlement_currency=settlement_currency,
            rate=settlement_rate,
            source=source,
        )
        payment_approved = True
        logger.info("First installment received - payment {} approved", payment.id)
        # approve_payment re-reads the row (FOR UPDATE + populate_existing) and
        # commits; re-apply on top of whatever it read so a concurrent update
        # can never be lowered or incremented twice.
        payment.installments_paid = max(
            payment.installments_paid or 0, installment_number
        )

    db.commit()

    if payment_approved:
        await _send_payment_confirmed_email_best_effort(payment, db_session=db)

    logger.info(
        "Installment {} recorded for payment {} (paid: {}/{})",
        installment_number,
        payment.id,
        payment.installments_paid,
        payment.installments_total,
    )

    return {"message": "Installment payment recorded"}


async def _handle_installment_plan_completed(
    raw_body: dict,
    db: Session,
) -> dict:
    """Handle the installment_plan_completed webhook event."""
    from loguru import logger

    payload = SimpleFIInstallmentPlanPayload(**raw_body)
    entity_id = payload.entity_id
    event_type = payload.event_type

    logger.info("Installment plan completed: {}", entity_id)

    payment = payments_crud.get_by_external_id(db, entity_id)
    if not payment:
        logger.warning("Payment not found for installment plan {}", entity_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    if not is_simplefi_plan(payment):
        logger.warning(
            "Payment {} is not marked as an installment plan but received "
            "installment_plan_completed webhook",
            payment.id,
        )

    installment_plan = payload.data.installment_plan
    _lock_payment(db, payment)

    # Idempotent: if already approved, only sync installments_paid. The
    # confirmation email was sent when the first installment approved payment.
    if payment.status == "approved":
        logger.info(
            "Payment {} already approved, syncing installments_paid", payment.id
        )
        payment.installments_paid = _synced_installments_paid(
            payment, installment_plan.paid_installments_count
        )
        db.commit()
        return {"message": "Installment plan completed - count synced"}

    if payment.status in _CLOSED_PAYMENT_STATUSES:
        return await _record_approval_on_closed_payment(
            db,
            payment,
            event_type=event_type,
            external_payment_id=entity_id,
            amount_charged=None,
        )

    # Edge case: plan completed but payment not approved
    logger.warning(
        "Payment {} not approved when installment_plan_completed received", payment.id
    )
    payment.installments_paid = _synced_installments_paid(
        payment, installment_plan.paid_installments_count
    )
    payment = payments_crud.approve_payment(db, payment.id)
    await _send_payment_confirmed_email_best_effort(payment, db_session=db)

    return {"message": "Installment plan payment approved successfully"}


def _sync_installment_plan_flag(payment: Payments, installments_total: int) -> bool:
    """Classify the plan from the buyer's pick; return True if the flag changed.

    SimpleFi creates a "plan" even when the buyer picks pay-in-full
    (number_of_installments = 1), so data consumers see it as a single
    payment. A later activation with more installments must reclassify it
    as a plan again, so the flag follows the total in both directions.
    Provider lookups don't depend on it (see ``is_simplefi_plan``).
    """
    from loguru import logger

    is_plan = installments_total > 1
    if getattr(payment, "is_installment_plan", None) == is_plan:
        return False
    payment.is_installment_plan = is_plan
    logger.info(
        "Payment {}: {} installment(s); is_installment_plan set to {}",
        payment.id,
        installments_total,
        is_plan,
    )
    return True


async def _handle_installment_plan_activated(
    raw_body: dict,
    db: Session,
) -> dict:
    """Handle the installment_plan_activated webhook event."""
    from loguru import logger

    payload = SimpleFIInstallmentPlanPayload(**raw_body)
    entity_id = payload.entity_id

    logger.info("Installment plan activated: {}", entity_id)

    payment = payments_crud.get_by_external_id(db, entity_id)
    if not payment:
        logger.warning("Payment not found for installment plan {}", entity_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    installment_plan = payload.data.installment_plan
    new_total = installment_plan.number_of_installments
    plan_source = _plan_payment_source(installment_plan)
    _lock_payment(db, payment)
    new_paid = _synced_installments_paid(
        payment, installment_plan.paid_installments_count
    )

    # Idempotent: a re-delivered activation must no-op cleanly. A *changed* number_of_installments would mean the buyer somehow
    # re-picked after activation — surface that as a warning rather than
    # silently overwriting, since downstream installment-counting depends on it.
    if payment.installments_total is not None:
        if payment.installments_total == new_total:
            changed = False
            if payment.installments_paid != new_paid:
                payment.installments_paid = new_paid
                changed = True
            if _sync_installment_plan_flag(payment, new_total):
                changed = True
            if (
                plan_source is not None
                and getattr(payment, "source", None) != plan_source
            ):
                payment.source = plan_source
                changed = True
            if changed:
                db.commit()
                return {"message": "Installment plan activation synced"}
            logger.info(
                "Payment {}: installments_total already set to {}; skipping",
                payment.id,
                new_total,
            )
            return {"message": "Installment plan already activated"}
        logger.warning(
            "Payment {}: installments_total changing {} -> {} on re-activation",
            payment.id,
            payment.installments_total,
            new_total,
        )

    payment.installments_total = new_total
    payment.installments_paid = new_paid

    _sync_installment_plan_flag(payment, new_total)

    # Activation is the only webhook that exposes the plan's rail/provider,
    # so record it here. Settlement must not downgrade it later (see
    # _handle_installment_payment).
    if plan_source is not None:
        payment.source = plan_source

    db.commit()

    logger.info(
        "Payment {}: installments_total updated to {}",
        payment.id,
        installment_plan.number_of_installments,
    )

    return {"message": "Installment plan activated successfully"}


async def _handle_installment_plan_cancelled(
    raw_body: dict,
    db: Session,
) -> dict:
    """Handle the installment_plan_cancelled webhook event."""
    from loguru import logger

    payload = SimpleFIInstallmentPlanPayload(**raw_body)
    entity_id = payload.entity_id

    logger.info("Installment plan cancelled: {}", entity_id)

    payment = payments_crud.get_by_external_id(db, entity_id)
    if not payment:
        logger.warning("Payment not found for installment plan {}", entity_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Read the status under the row lock so a cancellation racing the first
    # installment (or a duplicate delivery) is applied exactly once.
    _lock_payment(db, payment)
    old_status = payment.status

    # Idempotent: skip if already cancelled. The early return also keeps us
    # from double-restoring stock (the LEAST clamp is a backstop, not the
    # primary defence).
    if old_status == "cancelled":
        logger.info("Payment {} already cancelled. Skipping...", payment.id)
        return {"message": "Payment already cancelled"}

    # If the first installment had already approved the payment, attendee
    # products were assigned — revoke them before flipping status.
    if old_status == "approved":
        logger.info("Revoking products for cancelled payment {}", payment.id)
        payments_crud._remove_products_from_attendees(db, payment)

    # Restore stock for any in-progress plan (PENDING or APPROVED-partial).
    # The buyer abandoned mid-plan; we free inventory so other buyers can take
    # those tickets. This intentionally diverges from the documented
    # ``_restore_payment_stock`` contract (which limits APPROVED restores) —
    # installment plans never represent a fully-paid purchase when cancelled
    # by SimpleFi, so the refund-flow caveat doesn't apply. Duplicate webhook
    # delivery is already short-circuited by the already-cancelled check
    # above; the per-product LEAST clamp is the structural safety net.
    payments_crud._restore_payment_stock(db, payment)

    _stage_provider_closure_audit(
        db,
        payment,
        action=AuditAction.PAYMENT_CANCELLED_BY_PROVIDER,
        event_type=payload.event_type,
        external_id=entity_id,
        provider_status=payload.data.installment_plan.status,
    )
    payment.status = "cancelled"
    db.commit()

    logger.info("Payment {} cancelled (stock restored)", payment.id)
    return {"message": "Installment plan cancelled successfully"}


async def _handle_installment_plan_expired(
    raw_body: dict,
    db: Session,
) -> dict:
    """Handle the installment_plan_expired webhook event.

    ``raw_body`` has already been rebuilt from SimpleFI's record, which reports
    the plan as expired. A pending payment is expired through ``update_status``
    so its held stock, coupon use and credit are released. A plan that had
    already approved the payment (first installment charged) is left as is:
    the paid installments stand, and the expiry is recorded for an admin to
    review instead of revoking tickets automatically.
    """
    from loguru import logger

    payload = SimpleFIInstallmentPlanPayload(**raw_body)
    entity_id = payload.entity_id
    provider_status = payload.data.installment_plan.status

    logger.info("Installment plan expired: {}", entity_id)

    payment = payments_crud.get_by_external_id(db, entity_id)
    if not payment:
        logger.warning("Payment not found for installment plan {}", entity_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    # Read the status under the row lock so an installment approval racing
    # this expiry (or a duplicate delivery) is never overwritten.
    _lock_payment(db, payment)

    if payment.status == PaymentStatus.APPROVED.value:
        logger.warning(
            "Installment plan {} expired by SimpleFI after payment {} was approved "
            "(installments_paid={} of {}); leaving it approved for review",
            entity_id,
            payment.id,
            payment.installments_paid,
            payment.installments_total,
        )
        _stage_provider_closure_audit(
            db,
            payment,
            action=AuditAction.PAYMENT_PLAN_EXPIRED_NEEDS_REVIEW,
            event_type=payload.event_type,
            external_id=entity_id,
            provider_status=provider_status,
        )
        db.commit()
        return {"message": "Payment already approved"}

    if payment.status != PaymentStatus.PENDING.value:
        logger.info(
            "Payment {} already finalized (status={}). Skipping plan expiry.",
            payment.id,
            payment.status,
        )
        db.commit()
        return {"message": "Payment status unchanged"}

    _stage_provider_closure_audit(
        db,
        payment,
        action=AuditAction.PAYMENT_EXPIRED_BY_PROVIDER,
        event_type=payload.event_type,
        external_id=entity_id,
        provider_status=provider_status,
    )
    payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)
    logger.info(
        "Payment {} marked as expired via SimpleFI plan expiry (external_id: {})",
        payment.id,
        entity_id,
    )
    return {"message": "Payment marked as expired"}
