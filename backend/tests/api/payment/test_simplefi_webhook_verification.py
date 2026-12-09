"""SimpleFI notifications are confirmed against the SimpleFI API before any state change.

Handlers must act on the provider's record of a payment request or installment
plan, never on the values carried in the notification body.
"""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.attendee.models import AttendeeProducts
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus
from app.api.payment.simplefi_verification import (
    SimpleFIWebhookRejected,
    api_key_merchant_id,
    verified_webhook_body,
)
from app.api.tenant.models import Tenants
from app.core.redis import WebhookClaim
from tests._simplefi import (
    TEST_SIMPLEFI_API_KEY,
    TEST_SIMPLEFI_MERCHANT_ID,
    simplefi_test_api_key,
)
from tests.api.payment.test_integration_stock_lifecycle import (
    _make_direct_popup,
    _make_payment_with_product,
    _make_product,
)

PLAN_ID = "6b0000000000000000000001"
CHARGE_ID = "6b0000000000000000000002"
OTHER_ID = "6b0000000000000000000003"
MERCHANT = TEST_SIMPLEFI_MERCHANT_ID
OTHER_MERCHANT = "6a0000000000000000000009"


class FakeProvider:
    def __init__(
        self,
        payment_requests: dict[str, dict[str, Any]] | None = None,
        plans: dict[str, dict[str, Any]] | None = None,
        *,
        fail: bool = False,
    ) -> None:
        self.payment_requests = payment_requests or {}
        self.plans = plans or {}
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    def get_payment_request(self, payment_request_id: str) -> dict[str, Any]:
        self.calls.append(("payment_request", payment_request_id))
        if self.fail:
            raise RuntimeError("provider down; token=secret")
        if payment_request_id not in self.payment_requests:
            request = httpx.Request(
                "GET", f"https://simplefi.test/{payment_request_id}"
            )
            raise httpx.HTTPStatusError(
                "not found",
                request=request,
                response=httpx.Response(404, request=request),
            )
        return self.payment_requests[payment_request_id]

    def get_installment_plan(self, plan_id: str) -> dict[str, Any]:
        self.calls.append(("installment_plan", plan_id))
        if self.fail:
            raise RuntimeError("provider down")
        return self.plans[plan_id]


def _payment_request(
    pr_id: str,
    *,
    status: str = "approved",
    amount: float = 100.0,
    plan_id: str | None = None,
    payments: list[dict[str, Any]] | None = None,
    card_payment: dict[str, Any] | None = None,
    merchant_id: str = MERCHANT,
) -> dict[str, Any]:
    return {
        "id": pr_id,
        "merchant_id": merchant_id,
        "order_id": 1,
        "amount": amount,
        "amount_paid": amount if status == "approved" else 0,
        "currency": "USD",
        "reference": {},
        "status": status,
        "status_detail": status,
        "transactions": [],
        "card_payment": card_payment,
        "payments": payments or [],
        "installment_plan_id": plan_id,
    }


def _plan(
    status: str,
    *,
    paid: int = 1,
    total: int | None = 6,
    merchant_id: str = MERCHANT,
) -> dict[str, Any]:
    return {
        "id": PLAN_ID,
        "merchant_id": merchant_id,
        "status": status,
        "paid_installments_count": paid,
        "number_of_installments": total,
        "user_email": "buyer@example.com",
    }


def _payment_event(
    event_type: str,
    pr_id: str,
    *,
    plan_id: str | None = None,
    status: str = "approved",
    new_payment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": event_type,
        "entity_type": "payment_request",
        "entity_id": pr_id,
        "data": {
            "payment_request": _payment_request(
                pr_id, status=status, amount=1.0, plan_id=plan_id
            ),
            "new_payment": new_payment,
        },
    }


def _plan_event(event_type: str, *, status: str, paid: int) -> dict[str, Any]:
    return {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": event_type,
        "entity_type": "installment_plan",
        "entity_id": PLAN_ID,
        "data": {"installment_plan": _plan(status, paid=paid)},
    }


def _local_payment(external_id: str) -> SimpleNamespace:
    return SimpleNamespace(external_id=external_id)


def _verify(
    body: dict[str, Any],
    payment: SimpleNamespace,
    provider: FakeProvider,
    merchant_id: str | None = MERCHANT,
) -> dict[str, Any]:
    return verified_webhook_body(body, payment, provider, merchant_id)


def _reason(exc: pytest.ExceptionInfo[SimpleFIWebhookRejected]) -> tuple[int, str]:
    return exc.value.status_code, exc.value.reason


# ---------------------------------------------------------------------------
# Unit: verified_webhook_body
# ---------------------------------------------------------------------------


def test_approval_requires_provider_approved_status() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(CHARGE_ID, status="pending")})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(CHARGE_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_status_mismatch")


def test_genuine_approval_is_rebuilt_from_provider_record() -> None:
    card = {"provider": "stripe", "status": "approved", "coin": "USD"}
    provider = FakeProvider(
        {CHARGE_ID: _payment_request(CHARGE_ID, amount=250.0, card_payment=card)}
    )
    claimed = _payment_event(
        "new_card_payment",
        CHARGE_ID,
        new_payment={"provider": "other", "status": "approved"},
    )

    body = _verify(claimed, _local_payment(CHARGE_ID), provider)

    assert body["data"]["payment_request"]["amount"] == 250.0
    assert body["data"]["new_payment"] == card
    assert body["event_type"] == "new_card_payment"


def test_installment_charge_reusing_plan_id_is_rejected() -> None:
    # An installment charge is always a payment request distinct from its plan.
    provider = FakeProvider()

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", PLAN_ID, plan_id=PLAN_ID),
            _local_payment(PLAN_ID),
            FakeProvider({PLAN_ID: _payment_request(PLAN_ID, plan_id=PLAN_ID)}),
        )
    assert _reason(exc) == (409, "payment_request_mismatch")

    # SimpleFi has no payment request with the plan id.
    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", PLAN_ID, plan_id=PLAN_ID),
            _local_payment(PLAN_ID),
            provider,
        )
    assert _reason(exc) == (409, "payment_request_not_found")


def test_installment_charge_from_another_plan_is_rejected() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(CHARGE_ID, plan_id=OTHER_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID, plan_id=PLAN_ID),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_mismatch")


def test_unrelated_approved_payment_cannot_be_attached_to_a_plan() -> None:
    # Body claims the plan, but the approved payment request is a one-shot one.
    provider = FakeProvider({OTHER_ID: _payment_request(OTHER_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_payment", OTHER_ID, plan_id=PLAN_ID),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_mismatch")


def test_genuine_installment_charge_uses_provider_plan_link() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(CHARGE_ID, plan_id=PLAN_ID)})

    body = _verify(
        _payment_event("new_card_payment", CHARGE_ID),
        _local_payment(PLAN_ID),
        provider,
    )

    assert body["data"]["payment_request"]["installment_plan_id"] == PLAN_ID


def test_crypto_payment_hash_must_exist_on_provider_record() -> None:
    provider_payment = {
        "coin": "USDC",
        "hash": "0xreal",
        "amount": 100.0,
        "paid_at": "2026-12-08T00:00:00Z",
    }
    provider = FakeProvider(
        {CHARGE_ID: _payment_request(CHARGE_ID, payments=[provider_payment])}
    )
    unknown = {**provider_payment, "hash": "0xunknown", "amount": 1.0}

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_payment", CHARGE_ID, new_payment=unknown),
            _local_payment(CHARGE_ID),
            provider,
        )
    assert _reason(exc) == (409, "new_payment_not_found")

    body = _verify(
        _payment_event(
            "new_payment", CHARGE_ID, new_payment={**provider_payment, "amount": 1}
        ),
        _local_payment(CHARGE_ID),
        provider,
    )
    assert body["data"]["new_payment"] == provider_payment


def test_plan_completion_requires_provider_completed_status() -> None:
    provider = FakeProvider(plans={PLAN_ID: _plan("expired", paid=0)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_completed", status="completed", paid=5),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_status_mismatch")


def test_plan_completion_uses_provider_paid_count() -> None:
    provider = FakeProvider(plans={PLAN_ID: _plan("completed", paid=6)})

    body = _verify(
        _plan_event("installment_plan_completed", status="completed", paid=99),
        _local_payment(PLAN_ID),
        provider,
    )

    assert body["data"]["installment_plan"]["paid_installments_count"] == 6


def test_plan_cancellation_requires_provider_cancelled_status() -> None:
    # Cancellation revokes tickets, so it must match the provider state.
    provider = FakeProvider(plans={PLAN_ID: _plan("active")})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_cancelled", status="cancelled", paid=1),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_status_mismatch")


@pytest.mark.parametrize("provider_status", ["active", "cancelled", "completed"])
def test_plan_expiry_requires_provider_expired_status(provider_status: str) -> None:
    # Expiry releases the payment's holds, so it must match the provider state.
    provider = FakeProvider(plans={PLAN_ID: _plan(provider_status, paid=0)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_expired", status="expired", paid=0),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_status_mismatch")


def test_plan_expiry_is_rebuilt_from_provider_record() -> None:
    provider = FakeProvider(plans={PLAN_ID: _plan("expired", paid=0)})
    body = _plan_event("installment_plan_expired", status="expired", paid=3)

    verified = _verify(body, _local_payment(PLAN_ID), provider)

    assert verified["data"]["installment_plan"]["paid_installments_count"] == 0
    assert provider.calls == [("installment_plan", PLAN_ID)]


def test_plan_event_for_another_payment_is_rejected_without_provider_call() -> None:
    provider = FakeProvider(plans={PLAN_ID: _plan("completed")})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_completed", status="completed", paid=6),
            _local_payment(OTHER_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_mismatch")
    assert provider.calls == []


def test_activation_requires_installment_count() -> None:
    provider = FakeProvider(plans={PLAN_ID: _plan("active", total=None)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_activated", status="active", paid=0),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_not_activated")


def test_expiry_requires_provider_terminal_status() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(CHARGE_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("payment_request_expired", CHARGE_ID, status="expired"),
            _local_payment(CHARGE_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_status_mismatch")


def test_provider_failure_is_retryable() -> None:
    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(CHARGE_ID),
            FakeProvider(fail=True),
        )

    assert _reason(exc) == (503, "provider_unavailable")


def test_provider_returning_another_resource_is_rejected() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(OTHER_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(CHARGE_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_id_mismatch")


def test_unhandled_events_pass_through_without_provider_call() -> None:
    provider = FakeProvider()
    body = _payment_event("payment_request_created", CHARGE_ID, status="pending")

    assert _verify(body, _local_payment(CHARGE_ID), provider) is body
    assert provider.calls == []


def test_payment_request_from_another_merchant_is_rejected() -> None:
    provider = FakeProvider(
        {CHARGE_ID: _payment_request(CHARGE_ID, merchant_id=OTHER_MERCHANT)}
    )

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(CHARGE_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_merchant_mismatch")


def test_installment_charge_from_another_merchant_is_rejected() -> None:
    # Same plan link, but the charge lives under a different merchant.
    provider = FakeProvider(
        {
            CHARGE_ID: _payment_request(
                CHARGE_ID, plan_id=PLAN_ID, merchant_id=OTHER_MERCHANT
            )
        }
    )

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_merchant_mismatch")


def test_installment_plan_from_another_merchant_is_rejected() -> None:
    provider = FakeProvider(
        plans={PLAN_ID: _plan("completed", paid=6, merchant_id=OTHER_MERCHANT)}
    )

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _plan_event("installment_plan_completed", status="completed", paid=6),
            _local_payment(PLAN_ID),
            provider,
        )

    assert _reason(exc) == (409, "installment_plan_merchant_mismatch")


def test_unknown_api_key_merchant_fails_closed() -> None:
    provider = FakeProvider({CHARGE_ID: _payment_request(CHARGE_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", CHARGE_ID),
            _local_payment(CHARGE_ID),
            provider,
            merchant_id=None,
        )

    assert _reason(exc) == (503, "api_key_merchant_unknown")
    assert provider.calls == []


def test_remote_id_must_equal_local_external_id() -> None:
    # Approved request of the same merchant, but not the one this payment owns.
    provider = FakeProvider({OTHER_ID: _payment_request(OTHER_ID)})

    with pytest.raises(SimpleFIWebhookRejected) as exc:
        _verify(
            _payment_event("new_card_payment", OTHER_ID),
            _local_payment(CHARGE_ID),
            provider,
        )

    assert _reason(exc) == (409, "payment_request_mismatch")


@pytest.mark.parametrize(
    ("api_key", "expected"),
    [
        (TEST_SIMPLEFI_API_KEY, TEST_SIMPLEFI_MERCHANT_ID),
        (simplefi_test_api_key(merchant_id=None), None),
        (simplefi_test_api_key(merchant_id="  "), None),
        ("not-a-jwt", None),
        ("a.%%%.c", None),
        ("a.bm90LWpzb24.c", None),
        ("a.WyJsaXN0Il0.c", None),
    ],
)
def test_api_key_merchant_id(api_key: str, expected: str | None) -> None:
    assert api_key_merchant_id(api_key) == expected


# ---------------------------------------------------------------------------
# HTTP: the endpoint never approves on the body alone
# ---------------------------------------------------------------------------


def _post(client: TestClient, body: dict[str, Any]):
    return client.post(
        "/api/v1/payments/webhook/simplefi",
        content=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )


@pytest.fixture
def pending_payment(db: Session, tenant_a: Tenants) -> Payments:
    popup = _make_direct_popup(db, tenant_a)
    product = _make_product(
        db, tenant_a, popup, total_stock_cap=10, total_stock_remaining=9
    )
    return _make_payment_with_product(
        db,
        tenant_a,
        popup,
        product,
        external_id=f"sf-verify-{uuid.uuid4().hex[:12]}",
    )


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    fake = FakeProvider()
    keys: list[str] = []

    def factory(api_key: str) -> FakeProvider:
        keys.append(api_key)
        return fake

    monkeypatch.setattr("app.services.simplefi.get_simplefi_client", factory)
    # Exercise the handlers on every delivery: the database is the guard.
    monkeypatch.setattr(
        "app.core.redis.webhook_cache.claim",
        lambda _fingerprint: (WebhookClaim.ACQUIRED, "token"),
    )
    fake.api_keys = keys  # type: ignore[attr-defined]
    return fake


def test_unconfirmed_approval_leaves_payment_pending(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    external_id = pending_payment.external_id
    assert external_id is not None
    provider.payment_requests[external_id] = _payment_request(
        external_id, status="pending"
    )

    response = _post(client, _payment_event("new_card_payment", external_id))

    assert response.status_code == 409, response.text
    assert provider.api_keys == [TEST_SIMPLEFI_API_KEY]  # type: ignore[attr-defined]
    db.expire_all()
    assert db.get(Payments, pending_payment.id).status == PaymentStatus.PENDING.value
    assert (
        db.exec(
            select(AttendeeProducts).where(
                AttendeeProducts.payment_id == pending_payment.id
            )
        ).first()
        is None
    )


def test_unconfirmed_expiry_leaves_payment_pending(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    external_id = pending_payment.external_id
    assert external_id is not None
    provider.payment_requests[external_id] = _payment_request(
        external_id, status="pending"
    )

    response = _post(
        client,
        _payment_event("payment_request_expired", external_id, status="expired"),
    )

    assert response.status_code == 409, response.text
    db.expire_all()
    assert db.get(Payments, pending_payment.id).status == PaymentStatus.PENDING.value


def test_provider_confirmed_webhook_approves_payment(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    external_id = pending_payment.external_id
    assert external_id is not None
    provider.payment_requests[external_id] = _payment_request(external_id, amount=42.0)

    response = _post(
        client, _payment_event("new_payment", external_id, status="pending")
    )

    assert response.status_code == 200, response.text
    db.expire_all()
    payment = db.get(Payments, pending_payment.id)
    assert payment.status == PaymentStatus.APPROVED.value
    assert payment.amount_charged == 42


def test_provider_outage_leaves_payment_unchanged(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    provider.fail = True
    external_id = pending_payment.external_id
    assert external_id is not None

    response = _post(client, _payment_event("new_card_payment", external_id))

    assert response.status_code == 503
    assert "secret" not in response.text
    db.expire_all()
    assert db.get(Payments, pending_payment.id).status == PaymentStatus.PENDING.value


def test_api_key_without_merchant_does_not_change_payment(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    external_id = pending_payment.external_id
    assert external_id is not None
    provider.payment_requests[external_id] = _payment_request(external_id)
    popup = pending_payment.popup
    popup.simplefi_api_key = simplefi_test_api_key(merchant_id=None)
    db.add(popup)
    db.commit()

    response = _post(client, _payment_event("new_card_payment", external_id))

    assert response.status_code == 503
    assert provider.calls == []
    db.expire_all()
    assert db.get(Payments, pending_payment.id).status == PaymentStatus.PENDING.value


def test_cancelling_plan_without_installment_count_releases_payment(
    client: TestClient,
    db: Session,
    pending_payment: Payments,
    provider: FakeProvider,
) -> None:
    # A plan cancelled before the buyer picked a count carries
    # number_of_installments=null in both the notification and the provider
    # record. It must still be acknowledged and release the held stock;
    # rejecting it makes SimpleFI retry and then drop the notification.
    external_id = pending_payment.external_id
    assert external_id is not None
    plan = {
        "id": external_id,
        "merchant_id": MERCHANT,
        "status": "cancelled",
        "paid_installments_count": 0,
        "number_of_installments": None,
        "payment_method": None,
        "user_email": "buyer@example.com",
    }
    provider.plans[external_id] = plan
    body = {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": "installment_plan_cancelled",
        "entity_type": "installment_plan",
        "entity_id": external_id,
        "merchant_id": MERCHANT,
        "data": {"installment_plan": plan},
    }

    response = _post(client, body)

    assert response.status_code == 200, response.text
    db.expire_all()
    assert db.get(Payments, pending_payment.id).status == (
        PaymentStatus.CANCELLED.value
    )
    product = pending_payment.products_snapshot[0].product
    db.refresh(product)
    assert product.total_stock_remaining == 10
