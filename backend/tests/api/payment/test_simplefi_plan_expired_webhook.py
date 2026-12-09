"""SimpleFI ``installment_plan_expired`` releases the payment's holds.

The notification only says which plan changed: the plan is read back from the
SimpleFI API and the local payment is expired only when the provider reports
the plan as expired. Stock, coupon use and credit are released through
``update_status`` exactly once, whatever the delivery order or count.
"""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.attendee.models import AttendeeProducts
from app.api.audit_log.constants import AuditAction
from app.api.audit_log.models import AuditLog
from app.api.coupon.models import Coupons
from app.api.payment.crud import payments_crud
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus
from app.api.product.models import Products
from app.api.tenant.models import Tenants
from app.core.redis import WebhookClaim
from tests.api.payment.test_integration_stock_lifecycle import (
    _make_direct_popup,
    _make_payment_with_product,
    _make_product,
)
from tests.api.payment.test_pending_hold_pr3_sweeper import _make_coupon
from tests.api.payment.test_simplefi_webhook_verification import (
    MERCHANT,
    FakeProvider,
    _post,
)

STOCK_CAP = 10


def _plan_record(plan_id: str, status: str, *, paid: int = 0) -> dict[str, Any]:
    return {
        "id": plan_id,
        "merchant_id": MERCHANT,
        "status": status,
        "paid_installments_count": paid,
        "number_of_installments": 3,
        "payment_method": None,
        "user_email": "buyer@example.com",
    }


def _expired_event(plan_id: str) -> dict[str, Any]:
    # The notification body is never trusted: it claims "expired" even when
    # the provider record says otherwise.
    return {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": "installment_plan_expired",
        "entity_type": "installment_plan",
        "entity_id": plan_id,
        "merchant_id": MERCHANT,
        "data": {"installment_plan": _plan_record(plan_id, "expired")},
    }


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    fake = FakeProvider()
    monkeypatch.setattr("app.services.simplefi.get_simplefi_client", lambda _k: fake)
    # Run the handler on every delivery: the database is the idempotency guard.
    monkeypatch.setattr(
        "app.core.redis.webhook_cache.claim",
        lambda _fingerprint: (WebhookClaim.ACQUIRED, "token"),
    )
    return fake


@pytest.fixture
def plan_payment(db: Session, tenant_a: Tenants) -> Payments:
    """Pending installment-plan payment holding one unit of stock and a coupon."""
    popup = _make_direct_popup(db, tenant_a)
    product = _make_product(
        db,
        tenant_a,
        popup,
        total_stock_cap=STOCK_CAP,
        total_stock_remaining=STOCK_CAP - 1,
    )
    coupon = _make_coupon(db, popup, current_uses=2)
    payment = _make_payment_with_product(
        db,
        tenant_a,
        popup,
        product,
        external_id=uuid.uuid4().hex[:24],
    )
    payment.is_installment_plan = True
    payment.installments_paid = 0
    payment.coupon_id = coupon.id
    payment.coupon_code = coupon.code
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def _state(db: Session, payment: Payments) -> tuple[str, int | None, int]:
    db.expire_all()
    fresh = db.get(Payments, payment.id)
    assert fresh is not None
    product = db.get(Products, fresh.products_snapshot[0].product_id)
    coupon = db.get(Coupons, fresh.coupon_id)
    assert product is not None and coupon is not None
    return fresh.status, product.total_stock_remaining, coupon.current_uses


def _audit_actions(db: Session, payment: Payments) -> list[str]:
    return list(
        db.exec(select(AuditLog.action).where(AuditLog.entity_id == payment.id)).all()
    )


def test_confirmed_expiry_expires_payment_and_releases_holds(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
) -> None:
    plan_id = str(plan_payment.external_id)
    provider.plans[plan_id] = _plan_record(plan_id, "expired")

    response = _post(client, _expired_event(plan_id))

    assert response.status_code == 200, response.text
    assert response.json() == {"message": "Payment marked as expired"}
    assert provider.calls == [("installment_plan", plan_id)]
    assert _state(db, plan_payment) == (PaymentStatus.EXPIRED.value, STOCK_CAP, 1)
    assert _audit_actions(db, plan_payment) == [AuditAction.PAYMENT_EXPIRED_BY_PROVIDER]


@pytest.mark.parametrize("provider_status", ["active", "pending", "cancelled"])
def test_unconfirmed_expiry_leaves_payment_pending(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
    provider_status: str,
) -> None:
    plan_id = str(plan_payment.external_id)
    provider.plans[plan_id] = _plan_record(plan_id, provider_status)

    response = _post(client, _expired_event(plan_id))

    assert response.status_code == 409, response.text
    assert _state(db, plan_payment) == (
        PaymentStatus.PENDING.value,
        STOCK_CAP - 1,
        2,
    )
    assert _audit_actions(db, plan_payment) == []


def test_provider_outage_leaves_payment_pending(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
) -> None:
    provider.fail = True

    response = _post(client, _expired_event(str(plan_payment.external_id)))

    assert response.status_code == 503
    assert _state(db, plan_payment)[0] == PaymentStatus.PENDING.value


@pytest.mark.parametrize(
    "closed_status", [PaymentStatus.EXPIRED, PaymentStatus.CANCELLED]
)
def test_expiry_of_closed_payment_is_a_no_op(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
    closed_status: PaymentStatus,
) -> None:
    payments_crud.update_status(db, plan_payment.id, closed_status)
    before = _state(db, plan_payment)
    assert before == (closed_status.value, STOCK_CAP, 1)
    plan_id = str(plan_payment.external_id)
    provider.plans[plan_id] = _plan_record(plan_id, "expired")

    response = _post(client, _expired_event(plan_id))

    assert response.status_code == 200, response.text
    assert response.json() == {"message": "Payment status unchanged"}
    assert _state(db, plan_payment) == before
    assert _audit_actions(db, plan_payment) == []


def test_expiry_of_approved_plan_keeps_tickets_and_flags_review(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
) -> None:
    # First installment charged, then the buyer stops paying and SimpleFI
    # expires the plan. The paid tickets are not revoked automatically.
    payments_crud.approve_payment(db, plan_payment.id)
    tickets_before = db.exec(
        select(AttendeeProducts.attendee_id, AttendeeProducts.product_id).where(
            AttendeeProducts.payment_id == plan_payment.id
        )
    ).all()
    assert tickets_before
    before = _state(db, plan_payment)
    assert before[0] == PaymentStatus.APPROVED.value
    plan_id = str(plan_payment.external_id)
    provider.plans[plan_id] = _plan_record(plan_id, "expired", paid=1)

    for _ in range(2):
        response = _post(client, _expired_event(plan_id))
        assert response.status_code == 200, response.text
        assert response.json() == {"message": "Payment already approved"}

    assert _state(db, plan_payment) == before
    tickets_after = db.exec(
        select(AttendeeProducts.attendee_id, AttendeeProducts.product_id).where(
            AttendeeProducts.payment_id == plan_payment.id
        )
    ).all()
    assert sorted(tickets_after) == sorted(tickets_before)
    # One review entry, however many times the expiry is delivered.
    assert _audit_actions(db, plan_payment) == [
        AuditAction.PAYMENT_PLAN_EXPIRED_NEEDS_REVIEW
    ]


def test_redelivered_expiry_releases_holds_once(
    client: TestClient,
    db: Session,
    plan_payment: Payments,
    provider: FakeProvider,
) -> None:
    plan_id = str(plan_payment.external_id)
    provider.plans[plan_id] = _plan_record(plan_id, "expired")

    first = _post(client, _expired_event(plan_id))
    second = _post(client, _expired_event(plan_id))

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json() == {"message": "Payment status unchanged"}
    assert _state(db, plan_payment) == (PaymentStatus.EXPIRED.value, STOCK_CAP, 1)
    assert _audit_actions(db, plan_payment) == [AuditAction.PAYMENT_EXPIRED_BY_PROVIDER]


def test_expiry_of_unknown_plan_is_acknowledged_without_provider_call(
    client: TestClient,
    provider: FakeProvider,
) -> None:
    response = _post(client, _expired_event(uuid.uuid4().hex[:24]))

    assert response.status_code == 200, response.text
    assert response.json() == {"message": "Installment plan not found"}
    assert provider.calls == []
