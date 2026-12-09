import asyncio
import importlib
from types import SimpleNamespace

import pytest

from app.api.payment.router import _handle_payment_request_expired
from app.api.payment.schemas import PaymentStatus, SimpleFIWebhookPayload

payment_router_module = importlib.import_module("app.api.payment.router")


@pytest.fixture(autouse=True)
def provider_closure_audits(monkeypatch) -> list[tuple[object, dict]]:
    """The fake sessions can't hold audit rows; capture the staging calls.

    The audit entry itself is covered against a real database in
    ``tests/api/payment/test_simplefi_webhook_retry_safety.py``.
    """
    calls: list[tuple[object, dict]] = []
    monkeypatch.setattr(
        payment_router_module,
        "_stage_provider_closure_audit",
        lambda _db, payment, **kwargs: calls.append((payment, kwargs)),
    )
    return calls


class _LockableDB:
    """Stand-in session: the handler only takes a row lock on it."""

    def refresh(self, _obj, **_kwargs) -> None:
        pass


def _make_expired_payload(payment_request_id: str) -> SimpleFIWebhookPayload:
    return SimpleFIWebhookPayload.model_validate(
        {
            "id": "evt-expired-1",
            "event_type": "payment_request_expired",
            "entity_type": "payment_request",
            "entity_id": payment_request_id,
            "data": {
                "payment_request": {
                    "id": payment_request_id,
                    "order_id": 323,
                    "amount": 119.2,
                    "amount_paid": 0,
                    "currency": "USD",
                    "reference": {},
                    "status": "expired",
                    "status_detail": "expired",
                    "transactions": [],
                    "card_payment": None,
                    "payments": [],
                    "installment_plan_id": None,
                },
                "new_payment": None,
            },
        }
    )


def test_payment_request_expired_webhook_marks_pending_payment_expired(
    monkeypatch,
) -> None:
    external_id = "simplefi-expired-pr-1"
    payment = SimpleNamespace(
        id="payment-1",
        external_id=external_id,
        status=PaymentStatus.PENDING.value,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, requested_external_id: str):
            assert requested_external_id == external_id
            return payment

        def update_status(self, _db, payment_id, new_status):
            # Slice 3: handler now delegates to update_status (which runs
            # _restore_payment_stock before marking EXPIRED).
            assert payment_id == payment.id
            assert new_status == PaymentStatus.EXPIRED
            payment.status = new_status.value
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    result = asyncio.run(
        _handle_payment_request_expired(
            _make_expired_payload(external_id),
            _LockableDB(),
        )
    )

    assert result == {"message": "Payment marked as expired"}
    assert payment.status == PaymentStatus.EXPIRED.value


def test_payment_request_expired_webhook_does_not_expire_approved_payment(
    monkeypatch,
) -> None:
    external_id = "simplefi-approved-pr-1"
    payment = SimpleNamespace(
        id="payment-1",
        external_id=external_id,
        status=PaymentStatus.APPROVED.value,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, requested_external_id: str):
            assert requested_external_id == external_id
            return payment

        def update(self, _db, db_obj, obj_in):
            raise AssertionError("Approved payments must not be expired")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    result = asyncio.run(
        _handle_payment_request_expired(
            _make_expired_payload(external_id),
            _LockableDB(),
        )
    )

    assert result == {"message": "Payment already approved"}
    assert payment.status == PaymentStatus.APPROVED.value
