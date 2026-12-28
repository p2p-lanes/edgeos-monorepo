"""Snapshot paid orders and deliver them outside the approval path."""

import asyncio
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import TypedDict
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

import httpx
from loguru import logger
from sqlalchemy import or_, update
from sqlmodel import Session, col, select

from app.api.event_settings.crud import event_settings_crud
from app.api.outbound_webhook.models import OutboundWebhook
from app.api.outbound_webhook.schemas import PAYMENT_APPROVED, OutboundWebhookTestResult
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentType, UtmAttribution
from app.api.popup.models import Popups
from app.api.product.schemas import CATEGORY_TICKET
from app.core.db import engine
from app.services.background_tasks import spawn
from app.services.webhook_destinations import (
    InvalidWebhookDestination,
    resolve_destination,
)
from app.utils.encryption import decrypt

_ATTEMPTS = 3
_TIMEOUT = httpx.Timeout(3, connect=2)
_ATTEMPT_DEADLINE = 5
_MAX_RETRY_DELAY = 10.0
_CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}


@dataclass(frozen=True)
class WebhookTarget:
    id: UUID
    tenant_id: UUID
    url_encrypted: str
    signing_secret_encrypted: str


class PopupDetails(TypedDict):
    id: str
    name: str
    slug: str


class OrderItem(TypedDict):
    product_id: str
    name: str
    category: str
    quantity: int


class GroupDetails(TypedDict):
    id: str
    name: str
    slug: str


class OrderDetails(TypedDict):
    payment_id: str
    popup: PopupDetails
    amount: str
    currency: str
    items: list[OrderItem]
    ticket_count: int
    sale_time: str
    time_zone: str
    coupon_code: str | None
    discount_value: str | None
    group: GroupDetails | None
    attribution: dict[str, str] | None


def _popup_details(popup: Popups) -> PopupDetails:
    return {"id": str(popup.id), "name": popup.name, "slug": popup.slug}


def _order_details(
    *,
    payment_id: UUID,
    popup: PopupDetails,
    amount: Decimal,
    currency: str,
    items: list[OrderItem],
    sale_time: datetime,
    time_zone: str,
    coupon_code: str | None,
    discount_value: Decimal | None,
    group: GroupDetails | None,
    attribution: dict | None,
) -> tuple[str, OrderDetails]:
    # Only these explicitly allowlisted fields leave EdgeOS.
    ticket_count = sum(
        item["quantity"]
        for item in items
        if item["category"].lower() == CATEGORY_TICKET
    )
    currency = currency.upper()
    total = f"{_CURRENCY_SYMBOLS.get(currency, '')}{amount:,.2f} {currency}"
    local_time = sale_time.astimezone(ZoneInfo(time_zone))

    def escape(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def label(value: str) -> str:
        # Slack also auto-links bare domains and mentions outside <...>.
        value = " ".join(value.split())[:80]
        return escape(value.translate(str.maketrans("@.:`", "＠．：ʼ")))

    utm = {
        key: value.strip()[:256]
        for key in UtmAttribution.model_fields
        if isinstance(value := (attribution or {}).get(key), str)
        and value.strip()
        and not re.search(r"\S+@\S+\.\S+", value)
    }
    discount = (
        format(discount_value.normalize(), "f") if discount_value is not None else None
    )
    lines = [f"*{escape(popup['name'])}* — {total}"]
    lines.extend(f"{item['quantity']} × {escape(item['name'])}" for item in items)
    lines.extend(
        (f"Tickets: {ticket_count}", f"Sale time: {local_time:%Y-%m-%d %H:%M:%S %Z}")
    )
    if coupon_code:
        suffix = f" ({discount}% off)" if discount and discount_value else ""
        lines.append(f"Code: {label(coupon_code)}{suffix}")
    if group and group["name"]:
        lines.append(f"Group: {label(group['name'])}")
    if utm:
        lines.append("Source: " + " / ".join(label(value) for value in utm.values()))
    return "\n".join(lines), {
        "payment_id": str(payment_id),
        "popup": popup,
        "amount": f"{amount:.2f}",
        "currency": currency,
        "items": items,
        "ticket_count": ticket_count,
        "sale_time": sale_time.isoformat(),
        "time_zone": time_zone,
        "coupon_code": coupon_code,
        "discount_value": discount,
        "group": group,
        "attribution": utm or None,
    }


def schedule_payment_approved(
    session: Session, payment: Payments, sale_time: datetime
) -> None:
    popup_id = payment.popup_id
    if (
        popup_id is None
        or payment.amount <= 0
        or payment.payment_type == PaymentType.APPLICATION_FEE.value
        or payment.granted_by_user_id is not None
    ):
        return

    # A single indexed lookup returns early for tenants with no matching hook.
    # No HTTP or order-detail reads are needed in that case.
    targets = session.exec(
        select(
            OutboundWebhook.id,
            OutboundWebhook.url_encrypted,
            OutboundWebhook.signing_secret_encrypted,
        ).where(
            OutboundWebhook.tenant_id == payment.tenant_id,
            col(OutboundWebhook.enabled),
            or_(
                col(OutboundWebhook.popup_id).is_(None),
                OutboundWebhook.popup_id == popup_id,
            ),
            col(OutboundWebhook.event_types).contains([PAYMENT_APPROVED]),
        )
    ).all()
    if not targets:
        return

    items: dict[UUID, OrderItem] = {}
    for line in payment.products_snapshot:
        if (item := items.get(line.product_id)) is not None:
            item["quantity"] += line.quantity
        else:
            items[line.product_id] = {
                "product_id": str(line.product_id),
                "name": line.product_name,
                "category": line.product_category,
                "quantity": line.quantity,
            }
    group = payment.group
    attribution = (payment.buyer_snapshot or {}).get("attribution")
    text, data = _order_details(
        payment_id=payment.id,
        popup=_popup_details(payment.popup),
        amount=payment.amount,
        currency=payment.currency or "USD",
        coupon_code=payment.coupon_code,
        discount_value=payment.discount_value,
        group={"id": str(group.id), "name": group.name, "slug": group.slug}
        if group
        else None,
        attribution=attribution if isinstance(attribution, dict) else None,
        items=sorted(
            items.values(), key=lambda item: (item["name"], item["product_id"])
        ),
        sale_time=sale_time,
        time_zone=event_settings_crud.get_popup_timezone(session, popup_id),
    )
    for webhook_id, url, secret in targets:
        spawn(
            deliver,
            WebhookTarget(webhook_id, payment.tenant_id, url, secret),
            text,
            data,
        )


def test_order_details(
    popup: Popups | None, time_zone: str
) -> tuple[str, OrderDetails]:
    return _order_details(
        payment_id=uuid4(),
        popup=_popup_details(popup)
        if popup is not None
        else {
            "id": str(uuid4()),
            "name": "Example gathering",
            "slug": "example-gathering",
        },
        amount=Decimal("1500.00"),
        currency="USD",
        coupon_code="WELCOME10",
        discount_value=Decimal("10"),
        group={"id": str(uuid4()), "name": "Alumni", "slug": "alumni"},
        attribution={
            "utm_source": "newsletter",
            "utm_medium": "email",
            "utm_campaign": "launch",
        },
        items=[
            {
                "product_id": str(uuid4()),
                "name": "Weekend pass",
                "category": CATEGORY_TICKET,
                "quantity": 2,
            }
        ],
        sale_time=datetime.now(UTC),
        time_zone=time_zone,
    )


def _retry_delay(
    attempt: int, status_code: int | None, retry_after: str | None
) -> float:
    if status_code == 429 and retry_after:
        try:
            if retry_after.isdecimal():
                seconds = float(retry_after)
            else:
                date = parsedate_to_datetime(retry_after)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=UTC)
                seconds = (date - datetime.now(UTC)).total_seconds()
            return min(max(0.0, seconds), _MAX_RETRY_DELAY)
        except (ValueError, OverflowError):
            pass
    return 2.0**attempt


async def _post(
    target: WebhookTarget, delivery_id: UUID, body: bytes
) -> OutboundWebhookTestResult:
    url, address = await resolve_destination(decrypt(target.url_encrypted))
    pinned_url = url.copy_with(host=address)
    key = decrypt(target.signing_secret_encrypted).encode()
    # Use the bare transport: no environment proxies, redirect handling, or
    # HTTPX request log/spans containing the URL. No response body is read.
    async with httpx.AsyncHTTPTransport(trust_env=False) as transport:
        for attempt in range(_ATTEMPTS):
            timestamp = str(int(datetime.now(UTC).timestamp()))
            signature = hmac.digest(
                key, timestamp.encode() + b"." + body, "sha256"
            ).hex()
            request = httpx.Request(
                "POST",
                pinned_url,
                content=body,
                headers={
                    "Host": url.netloc.decode("ascii"),
                    "Content-Type": "application/json",
                    "X-EdgeOS-Event": PAYMENT_APPROVED,
                    "X-EdgeOS-Delivery": str(delivery_id),
                    "X-EdgeOS-Signature": f"t={timestamp},v1={signature}",
                },
                # Preserve TLS SNI and certificate verification for the original host.
                extensions={
                    "timeout": _TIMEOUT.as_dict(),
                    "sni_hostname": url.raw_host.decode("ascii"),
                },
            )
            status_code = retry_after = None
            try:
                async with asyncio.timeout(_ATTEMPT_DEADLINE):
                    response = await transport.handle_async_request(request)
                    try:
                        status_code = response.status_code
                        retry_after = response.headers.get("Retry-After")
                    finally:
                        await response.aclose()
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt == _ATTEMPTS - 1:
                    raise
            else:
                ok = 200 <= status_code < 300
                if attempt == _ATTEMPTS - 1 or not (
                    status_code == 429 or 500 <= status_code < 600
                ):
                    return OutboundWebhookTestResult(status_code=status_code, ok=ok)
            await asyncio.sleep(_retry_delay(attempt, status_code, retry_after))
    raise AssertionError("Webhook attempt loop must return or raise")


def _record_delivery(
    target: WebhookTarget, completed_at: datetime, status: str
) -> None:
    try:
        with Session(engine) as session:
            session.exec(
                update(OutboundWebhook)
                .where(
                    OutboundWebhook.id == target.id,
                    OutboundWebhook.tenant_id == target.tenant_id,
                    or_(
                        col(OutboundWebhook.last_delivery_at).is_(None),
                        col(OutboundWebhook.last_delivery_at) <= completed_at,
                    ),
                )
                .values(last_delivery_at=completed_at, last_delivery_status=status)
            )
            session.commit()
    except Exception as exc:
        logger.warning(
            "Could not record delivery webhook_id={} error_type={}",
            target.id,
            type(exc).__name__,
        )


async def deliver(
    target: WebhookTarget, text: str, data: OrderDetails, *, test: bool = False
) -> OutboundWebhookTestResult:
    # Live sends are scheduled only by the committed PENDING -> APPROVED
    # transition (serialized by the payment row lock), so each payment reaches
    # each webhook once. The delivery id stays deterministic per (webhook,
    # payment) so receivers can still deduplicate by X-EdgeOS-Delivery.
    delivery_id = uuid4() if test else uuid5(target.id, data["payment_id"])
    body = json.dumps(
        {
            "id": str(delivery_id),
            "type": PAYMENT_APPROVED,
            "test": test,
            "created_at": data["sale_time"],
            "text": f"*TEST* · {text}" if test else text,
            "data": data,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    try:
        result = await _post(target, delivery_id, body)
    except (TimeoutError, httpx.TimeoutException):
        result = OutboundWebhookTestResult(status_code=None, ok=False, error="timeout")
    except InvalidWebhookDestination as exc:
        result = OutboundWebhookTestResult(status_code=None, ok=False, error=str(exc))
    except Exception as exc:
        # Never log the HTTPX exception itself: its URL can contain credentials.
        logger.warning(
            "Delivery failed webhook_id={} delivery_id={} error_type={}",
            target.id,
            delivery_id,
            type(exc).__name__,
        )
        result = OutboundWebhookTestResult(status_code=None, ok=False, error="error")

    if test:
        # The caller shows the TEST result directly; recording it would hide the
        # outcome of the last live delivery.
        return result
    if result.status_code is not None:
        status = str(result.status_code)
    else:
        status = "timeout" if result.error == "timeout" else "error"
    await asyncio.to_thread(_record_delivery, target, datetime.now(UTC), status)
    return result
