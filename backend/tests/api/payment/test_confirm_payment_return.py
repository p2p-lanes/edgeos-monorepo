"""Owned Portal confirmation reads provider status without cancelling checkout."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlmodel import Session, select

from app.api.attendee.models import AttendeeProducts
from app.api.payment.models import PaymentProducts, Payments
from app.core.request_limit import ConcurrencyLimitMiddleware
from app.core.security import create_access_token
from app.services import payment_notifications
from tests.api.payment._pending_hold_helpers import make_human
from tests.api.payment.test_purchase_confirmation_events import (
    approved_payment_request,
    confirmed_purchase,  # noqa: F401
)


@pytest.fixture
def returned_payment(request, db, monkeypatch):
    payment_id, _, events, _, webhook = request.getfixturevalue("confirmed_purchase")
    payment = db.get(Payments, payment_id)
    provider = MagicMock()
    provider.get_payment_request_status.return_value = SimpleNamespace(
        id=payment.external_id, status="approved", amount_charged=Decimal("100")
    )
    provider.get_payment_request.side_effect = approved_payment_request
    factory = MagicMock(return_value=provider)
    monkeypatch.setattr("app.services.simplefi.get_simplefi_client", factory)
    headers = {
        "Authorization": f"Bearer {create_access_token(subject=payment.application.human_id, token_type='human')}",
        "X-Tenant-Id": str(payment.tenant_id),
    }
    path = f"/api/v1/payments/my/{payment_id}/confirm"
    return payment, provider, factory, headers, path, events, webhook


def test_return_confirms_once_without_cancel(returned_payment, client, db):
    payment, provider, _, headers, path, events, webhook = returned_payment
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"id": str(payment.id), "status": "approved"}
    assert client.post(path, headers=headers).json() == response.json()
    assert webhook().status_code == 200
    db.refresh(payment)
    assert payment.status == "approved"
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    provider.get_payment_request_status.assert_called_once_with(payment.external_id)
    provider.cancel_payment_request.assert_not_called()


@pytest.mark.parametrize("remote_status", ["pending", "rejected", "unknown"])
def test_unconfirmed_return_never_approves_or_cancels(
    returned_payment, client, db, remote_status
):
    payment, provider, _, headers, path, events, _ = returned_payment
    provider.get_payment_request_status.return_value.status = remote_status
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    db.refresh(payment)
    assert payment.status == "pending"
    assert not events
    provider.cancel_payment_request.assert_not_called()


@pytest.mark.parametrize("failure", ["unreachable", "mismatched_reference"])
def test_provider_failure_does_not_change_payment(
    returned_payment, client, db, failure
):
    payment, provider, _, headers, path, events, _ = returned_payment
    if failure == "unreachable":
        provider.get_payment_request_status.side_effect = RuntimeError(
            "provider unavailable"
        )
    else:
        provider.get_payment_request_status.return_value.id = "another-payment"
    response = client.post(path, headers=headers)
    assert response.status_code == 502
    db.refresh(payment)
    assert payment.status == "pending"
    assert not events
    provider.cancel_payment_request.assert_not_called()


def test_confirmation_requires_owner_before_provider(
    returned_payment, client, db, tenant_a, tenant_b
):
    payment, provider, _, headers, path, events, _ = returned_payment
    stranger = make_human(db, tenant_a)
    db.commit()
    wrong_owner = {
        **headers,
        "Authorization": f"Bearer {create_access_token(subject=stranger.id, token_type='human')}",
    }
    assert client.post(path, headers=wrong_owner).status_code == 404
    other_tenant_human = make_human(db, tenant_b)
    db.commit()
    other_tenant_headers = {
        "Authorization": f"Bearer {create_access_token(subject=other_tenant_human.id, token_type='human')}",
        "X-Tenant-Id": str(tenant_b.id),
    }
    assert client.post(path, headers=other_tenant_headers).status_code == 404
    assert client.post(
        path, headers={"X-Tenant-Id": str(payment.tenant_id)}
    ).status_code in (401, 403)
    provider.get_payment_request_status.assert_not_called()
    assert not events


def test_webhook_before_return_does_not_redispatch(returned_payment, client):
    payment, provider, _, headers, path, events, webhook = returned_payment
    assert webhook().status_code == 200
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    provider.get_payment_request_status.assert_not_called()


def test_confirmation_keeps_local_status_get_read_only(returned_payment, client, db):
    payment, provider, _, headers, path, events, _ = returned_payment
    response = client.get(path.removesuffix("/confirm") + "/status", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    db.refresh(payment)
    assert payment.status == "pending"
    provider.get_payment_request_status.assert_not_called()
    assert not events


@pytest.mark.parametrize("local_state", ["cancelled", "expired", "rejected"])
def test_terminal_local_payment_is_not_revived(
    returned_payment, client, db, local_state
):
    payment, provider, _, headers, path, events, _ = returned_payment
    payment.status = local_state
    db.add(payment)
    db.commit()
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == local_state
    db.refresh(payment)
    assert payment.status == local_state
    assert not events
    provider.get_payment_request_status.assert_not_called()


@pytest.mark.parametrize("terminal", ["cancelled", "expired", "rejected"])
def test_provider_approval_does_not_override_a_concurrent_cancellation(
    returned_payment, client, db, test_engine, terminal
):
    payment, provider, _, headers, path, events, _ = returned_payment

    def read_provider_status(_external_id):
        with Session(test_engine) as concurrent:
            row = concurrent.get(Payments, payment.id)
            row.status = terminal
            concurrent.add(row)
            concurrent.commit()
        return SimpleNamespace(
            id=payment.external_id, status="approved", amount_charged=Decimal("100")
        )

    provider.get_payment_request_status.side_effect = read_provider_status
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == terminal
    db.refresh(payment)
    assert payment.status == terminal
    assert not events


@pytest.mark.parametrize("unsupported", ["installment", "other_source"])
def test_other_payment_paths_keep_their_confirmation_handling(
    returned_payment, client, db, unsupported
):
    payment, provider, _, headers, path, events, _ = returned_payment
    if unsupported == "installment":
        payment.is_installment_plan = True
    else:
        payment.source = "Stripe"
    db.add(payment)
    db.commit()
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    db.refresh(payment)
    assert payment.status == "pending"
    assert not events
    provider.get_payment_request_status.assert_not_called()


def test_pay_in_full_plan_is_not_looked_up_as_payment_request(
    returned_payment, client, db
):
    """An activated 1-installment plan keeps a plan id as external_id even
    though is_installment_plan is False; confirm must not query it as a
    payment request (SimpleFI answers 404 and the buyer would get a 502)."""
    payment, provider, _, headers, path, events, _ = returned_payment
    payment.is_installment_plan = False
    payment.installments_total = 1
    payment.installments_paid = 0
    db.add(payment)
    db.commit()
    provider.get_payment_request_status.side_effect = RuntimeError("404")
    response = client.post(path, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    db.refresh(payment)
    assert payment.status == "pending"
    assert not events
    provider.get_payment_request_status.assert_not_called()


@pytest.fixture
def without_request_limit(monkeypatch):
    """Let a request start while another is in flight.

    The test below delivers the webhook from inside the provider read and
    waits for its response, which needs two requests in flight at once. With
    the default limit of one per worker the nested request would queue behind
    the outer one forever. In production SimpleFI does not wait for our
    webhook before answering, so the webhook only queues until confirm ends.
    """

    async def passthrough(self, scope, receive, send):
        await self.app(scope, receive, send)

    monkeypatch.setattr(ConcurrencyLimitMiddleware, "__call__", passthrough)


@pytest.mark.usefixtures("without_request_limit")
def test_webhook_during_provider_read(returned_payment, client, db):
    payment, provider, _, headers, path, events, webhook = returned_payment

    def provider_read(_external_id):
        assert webhook().status_code == 200
        return SimpleNamespace(
            id=payment.external_id, status="approved", amount_charged=Decimal("100")
        )

    provider.get_payment_request_status.side_effect = provider_read
    assert client.post(path, headers=headers).json() == {
        "id": str(payment.id),
        "status": "approved",
    }
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    db.expire_all()
    line_ids = [
        line.id
        for line in db.exec(
            select(PaymentProducts).where(PaymentProducts.payment_id == payment.id)
        ).all()
    ]
    lines = db.exec(
        select(AttendeeProducts).where(
            AttendeeProducts.payment_product_id.in_(line_ids)
        )
    ).all()
    assert len(lines) == 1
    provider.cancel_payment_request.assert_not_called()


def test_unsigned_client_approval_is_ignored(returned_payment, client, db):
    payment, provider, _, headers, path, events, _ = returned_payment
    provider.get_payment_request_status.return_value.status = "pending"
    response = client.post(
        path + "?status=approved&data=approved",
        headers=headers,
        json={"status": "approved", "paid": True},
    )
    assert response.status_code == 200
    assert response.json() == {"id": str(payment.id), "status": "pending"}
    db.refresh(payment)
    assert payment.status == "pending"
    assert not events
    provider.cancel_payment_request.assert_not_called()


# ---------------------------------------------------------------------------
# amount_charged is recorded whichever path approves first
# ---------------------------------------------------------------------------


@pytest.fixture
def confirmation_emails(monkeypatch):
    sender = AsyncMock()
    monkeypatch.setattr(payment_notifications, "_send_payment_confirmed_email", sender)
    return sender


def test_portal_first_records_amount_charged_and_webhook_does_not_redispatch(
    returned_payment, client, db, confirmation_emails
):
    payment, provider, _, headers, path, events, webhook = returned_payment
    provider.get_payment_request_status.return_value.amount_charged = Decimal("75")
    assert client.post(path, headers=headers).json()["status"] == "approved"
    db.refresh(payment)
    assert payment.amount_charged == Decimal("75")

    assert webhook().status_code == 200
    db.refresh(payment)
    # The verified webhook record says 100; the first verified value stays.
    assert payment.amount_charged == Decimal("75")
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    assert confirmation_emails.await_count == 1


def test_webhook_first_records_amount_charged_and_portal_is_a_noop(
    returned_payment, client, db, confirmation_emails
):
    payment, provider, _, headers, path, events, webhook = returned_payment
    assert webhook().status_code == 200
    db.refresh(payment)
    assert payment.status == "approved"
    assert payment.amount_charged == Decimal("100")

    assert client.post(path, headers=headers).json()["status"] == "approved"
    db.refresh(payment)
    assert payment.amount_charged == Decimal("100")
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    assert confirmation_emails.await_count == 1
    provider.get_payment_request_status.assert_not_called()


def test_webhook_fills_missing_amount_on_approved_payment_once(
    returned_payment, client, db, confirmation_emails
):
    """Payments approved before the fix kept amount_charged NULL; a webhook
    replay completes it without emails, Purchase events or duplicate tickets."""
    payment, provider, _, headers, path, events, webhook = returned_payment
    provider.get_payment_request_status.return_value.amount_charged = None
    assert client.post(path, headers=headers).json()["status"] == "approved"
    db.refresh(payment)
    assert payment.amount_charged is None
    assert confirmation_emails.await_count == 1

    for _ in range(2):
        assert webhook().status_code == 200
    db.expire_all()
    payment = db.get(Payments, payment.id)
    assert payment.amount_charged == Decimal("100")
    assert dict(events) == {"meta": [payment.id], "ga4": [payment.id]}
    assert confirmation_emails.await_count == 1
    line_ids = [
        line.id
        for line in db.exec(
            select(PaymentProducts).where(PaymentProducts.payment_id == payment.id)
        ).all()
    ]
    assert (
        len(
            db.exec(
                select(AttendeeProducts).where(
                    AttendeeProducts.payment_product_id.in_(line_ids)
                )
            ).all()
        )
        == 1
    )


def _real_status_reader(monkeypatch, provider, record: dict) -> None:
    """Route the status read through the real client parsing of ``record``."""
    from app.services.simplefi.client import SimpleFIClient

    monkeypatch.setattr(
        SimpleFIClient, "_make_request", lambda _self, _method, _endpoint: record
    )
    provider.get_payment_request_status.side_effect = (
        lambda external_id: SimpleFIClient("unused").get_payment_request_status(
            external_id
        )
    )


def test_portal_confirm_records_card_surcharge_final_amount(
    returned_payment, client, db, monkeypatch, confirmation_emails
):
    payment, provider, _, headers, path, _, _ = returned_payment
    record = approved_payment_request(payment.external_id)
    record["card_payment"] = {
        "provider": "stripe",
        "status": "correct",
        "coin": "USD",
        "price_details": {"currency": "USD", "final_amount": 104.5, "rate": 1.0},
    }
    _real_status_reader(monkeypatch, provider, {"payment_request": record})
    assert client.post(path, headers=headers).json()["status"] == "approved"
    db.refresh(payment)
    assert payment.amount == Decimal("100")
    assert payment.amount_charged == Decimal("104.50")
    assert confirmation_emails.await_count == 1


def test_portal_confirm_without_price_details_falls_back_to_amount(
    returned_payment, client, db, monkeypatch, confirmation_emails
):
    payment, provider, _, headers, path, _, _ = returned_payment
    record = approved_payment_request(payment.external_id)
    record["amount"] = 98
    record["card_payment"] = {"provider": "stripe", "status": "correct"}
    _real_status_reader(monkeypatch, provider, {"payment_request": record})
    assert client.post(path, headers=headers).json()["status"] == "approved"
    db.refresh(payment)
    assert payment.amount_charged == Decimal("98")
    assert confirmation_emails.await_count == 1
