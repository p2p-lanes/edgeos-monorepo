"""Provider-confirmed processing of SimpleFI notifications.

Notifications are treated as "resource X changed" signals. Before any handler
runs, the referenced payment request or installment plan is read from the
SimpleFI API with the merchant API key that created it, the record is checked
against the local payment, and the notification body is rebuilt from that
record so handlers only ever act on provider state.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import TYPE_CHECKING, Any, Protocol

import httpx
from loguru import logger

if TYPE_CHECKING:
    from sqlmodel import Session

    from app.api.payment.models import Payments


PAYMENT_REQUEST_EVENT_STATUSES: dict[str, frozenset[str]] = {
    "new_payment": frozenset({"approved"}),
    "new_card_payment": frozenset({"approved"}),
    "payment_request_expired": frozenset(
        {"expired", "canceled", "cancelled", "refunded"}
    ),
}

INSTALLMENT_PLAN_EVENT_STATUSES: dict[str, frozenset[str]] = {
    "installment_plan_activated": frozenset({"active", "completed"}),
    "installment_plan_completed": frozenset({"completed"}),
    "installment_plan_cancelled": frozenset({"cancelled", "canceled"}),
    "installment_plan_expired": frozenset({"expired"}),
}


class SimpleFIResourceReader(Protocol):
    def get_payment_request(self, payment_request_id: str) -> dict[str, Any]: ...

    def get_installment_plan(self, plan_id: str) -> dict[str, Any]: ...


class SimpleFIWebhookRejected(Exception):
    """The webhook could not be confirmed against the SimpleFI API.

    ``status_code`` is the HTTP status returned to the caller. 409 and 503 are
    deliberately non-2xx so that a genuine SimpleFi notification that raced
    the provider state is redelivered later.
    """

    def __init__(self, status_code: int, reason: str) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


def requires_provider_verification(event_type: object) -> bool:
    return (
        event_type in PAYMENT_REQUEST_EVENT_STATUSES
        or event_type in INSTALLMENT_PLAN_EVENT_STATUSES
    )


def resolve_simplefi_credentials(
    db: Session, payment: Payments
) -> tuple[str | None, str | None]:
    """API key and webhook public key of the account that created ``payment``.

    The sales flow's account wins when it has an API key, else the popup's.
    The public key always comes from the same place as the API key: a flow
    that only sets a public key still uses the popup's account, and its key.
    """
    from app.api.sales_flow.models import SalesFlows

    flow = db.get(SalesFlows, payment.sales_flow_id) if payment.sales_flow_id else None
    if flow is not None and flow.simplefi_api_key:
        return flow.simplefi_api_key, flow.simplefi_webhook_public_key
    popup = payment.popup
    if popup is None:
        return None, None
    return popup.simplefi_api_key, popup.simplefi_webhook_public_key


def resolve_simplefi_api_key(db: Session, payment: Payments) -> str | None:
    """API key of the merchant that created ``payment`` (sales flow, then popup)."""
    return resolve_simplefi_credentials(db, payment)[0]


def api_key_merchant_id(api_key: str) -> str | None:
    """``merchant_id`` claim of a SimpleFI API key, or None when absent.

    SimpleFI API keys are JWTs issued to EdgeOS. The signature is not checked
    here: the key is our own credential and the claim only says which merchant
    the provider records must belong to.
    """
    parts = api_key.split(".")
    if len(parts) != 3:
        return None
    segment = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(segment))
    except (binascii.Error, ValueError):
        return None
    merchant_id = claims.get("merchant_id") if isinstance(claims, dict) else None
    if not isinstance(merchant_id, str) or not merchant_id.strip():
        return None
    return merchant_id.strip()


def _normalized_status(record: dict[str, Any]) -> str:
    status = record.get("status")
    return status.strip().lower() if isinstance(status, str) else ""


def _fetch(fetch, resource_id: str, kind: str, merchant_id: str) -> dict[str, Any]:
    try:
        record = fetch(resource_id)
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        logger.warning(
            "SimpleFI webhook verification: {} {} returned {}",
            kind,
            resource_id,
            status_code,
        )
        if status_code in (401, 403, 404):
            # The merchant behind this payment has no such resource.
            raise SimpleFIWebhookRejected(409, f"{kind}_not_found") from None
        raise SimpleFIWebhookRejected(503, "provider_unavailable") from None
    except Exception:
        # Provider exceptions can include credentials or buyer data; keep them
        # out of logs and responses.
        logger.warning(
            "SimpleFI webhook verification: could not fetch {} {}", kind, resource_id
        )
        raise SimpleFIWebhookRejected(503, "provider_unavailable") from None
    if str(record.get("id")) != resource_id:
        raise SimpleFIWebhookRejected(409, f"{kind}_id_mismatch")
    # Lookups are not always confined to the caller's merchant on SimpleFI's
    # side, so the record must explicitly belong to the payment's merchant.
    if str(record.get("merchant_id") or "") != merchant_id:
        raise SimpleFIWebhookRejected(409, f"{kind}_merchant_mismatch")
    return record


def _verified_installment_plan_body(
    raw_body: dict[str, Any],
    payment: Payments,
    client: SimpleFIResourceReader,
    merchant_id: str,
) -> dict[str, Any]:
    event_type = raw_body["event_type"]
    plan_id = raw_body.get("entity_id")
    if not isinstance(plan_id, str) or plan_id != payment.external_id:
        raise SimpleFIWebhookRejected(409, "installment_plan_mismatch")

    plan = _fetch(client.get_installment_plan, plan_id, "installment_plan", merchant_id)
    if _normalized_status(plan) not in INSTALLMENT_PLAN_EVENT_STATUSES[event_type]:
        raise SimpleFIWebhookRejected(409, "installment_plan_status_mismatch")
    if (
        event_type == "installment_plan_activated"
        and plan.get("number_of_installments") is None
    ):
        raise SimpleFIWebhookRejected(409, "installment_plan_not_activated")

    return {**raw_body, "data": {"installment_plan": plan}}


def _verified_new_payment(
    raw_new_payment: object, payment_request: dict[str, Any]
) -> dict[str, Any] | None:
    """Swap the claimed ``new_payment`` for the matching provider entry."""
    if not isinstance(raw_new_payment, dict):
        return None

    claimed_hash = raw_new_payment.get("hash")
    if claimed_hash is not None:
        for provider_payment in payment_request.get("payments") or []:
            if (
                isinstance(provider_payment, dict)
                and provider_payment.get("hash") == claimed_hash
            ):
                return provider_payment
        raise SimpleFIWebhookRejected(409, "new_payment_not_found")

    card_payment = payment_request.get("card_payment")
    if isinstance(card_payment, dict):
        return card_payment
    return None


def _verified_payment_request_body(
    raw_body: dict[str, Any],
    payment: Payments,
    client: SimpleFIResourceReader,
    merchant_id: str,
) -> dict[str, Any]:
    event_type = raw_body["event_type"]
    data = raw_body.get("data")
    claimed_request = data.get("payment_request") if isinstance(data, dict) else None
    payment_request_id = (
        claimed_request.get("id") if isinstance(claimed_request, dict) else None
    )
    if not isinstance(payment_request_id, str) or not payment_request_id:
        raise SimpleFIWebhookRejected(400, "missing_payment_request_id")

    payment_request = _fetch(
        client.get_payment_request, payment_request_id, "payment_request", merchant_id
    )

    # The provider record, not the body, decides which local payment this is:
    # a one-shot payment stores the payment request id, an installment plan
    # stores the plan id and each charge is a distinct payment request.
    plan_id = payment_request.get("installment_plan_id")
    if plan_id:
        if plan_id != payment.external_id or payment_request_id == plan_id:
            raise SimpleFIWebhookRejected(409, "payment_request_mismatch")
    elif payment_request_id != payment.external_id:
        raise SimpleFIWebhookRejected(409, "payment_request_mismatch")

    if (
        _normalized_status(payment_request)
        not in PAYMENT_REQUEST_EVENT_STATUSES[event_type]
    ):
        raise SimpleFIWebhookRejected(409, "payment_request_status_mismatch")

    verified_data: dict[str, Any] = {"payment_request": payment_request}
    if event_type in ("new_payment", "new_card_payment"):
        verified_data["new_payment"] = _verified_new_payment(
            data.get("new_payment") if isinstance(data, dict) else None,
            payment_request,
        )
    return {**raw_body, "data": verified_data}


def verified_webhook_body(
    raw_body: dict[str, Any],
    payment: Payments,
    client: SimpleFIResourceReader,
    merchant_id: str | None,
) -> dict[str, Any]:
    """Return ``raw_body`` rebuilt from the provider's records.

    ``merchant_id`` is the merchant of the API key that created ``payment``
    (see ``api_key_merchant_id``). Raises ``SimpleFIWebhookRejected`` when the
    notification cannot be confirmed: the merchant is unknown, the referenced
    resource does not belong to ``payment`` or its merchant, or its provider
    status does not support the claimed event.
    """
    event_type = raw_body.get("event_type")
    if not requires_provider_verification(event_type):
        return raw_body
    if not merchant_id:
        raise SimpleFIWebhookRejected(503, "api_key_merchant_unknown")
    if event_type in INSTALLMENT_PLAN_EVENT_STATUSES:
        return _verified_installment_plan_body(raw_body, payment, client, merchant_id)
    return _verified_payment_request_body(raw_body, payment, client, merchant_id)
