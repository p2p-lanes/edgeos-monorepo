"""The real SimpleFI client works end to end against the test fake."""

from decimal import Decimal

import httpx
import pytest
from tenacity import RetryError

from app.services.simplefi.client import CancelOutcome, SimpleFIClient
from tests._simplefi import TEST_SIMPLEFI_API_KEY, FakeSimpleFI


@pytest.fixture
def client() -> SimpleFIClient:
    return SimpleFIClient(TEST_SIMPLEFI_API_KEY)


def test_payment_request_lifecycle(simplefi: FakeSimpleFI, client) -> None:
    created = client.create_payment(
        amount=Decimal("120"), popup_slug="popup", tenant_slug="tenant"
    )
    assert not created.is_installment_plan
    assert client.get_payment_request_status(created.id).status == "pending"

    simplefi.set_status(created.id, "approved", amount=118.5)
    status = client.get_payment_request_status(created.id)
    assert (status.status, status.amount_charged) == ("approved", Decimal("118.5"))

    body = simplefi.calls("POST", "/payment_requests")[0].content
    assert b'"amount":120.0' in body.replace(b" ", b"")


def test_installment_plan_status_and_cancel(simplefi: FakeSimpleFI, client) -> None:
    created = client.create_payment(
        amount=Decimal("300"),
        popup_slug="popup",
        tenant_slug="tenant",
        max_installments=3,
        user_email="buyer@example.com",
    )
    assert created.is_installment_plan
    simplefi.set_status(created.id, "pending", paid_installments_count=0)
    assert client.get_installment_plan_status(created.id).paid_installments_count == 0

    assert client.cancel_installment_plan(created.id) == CancelOutcome.CANCELED
    assert simplefi.installment_plans[created.id]["status"] == "cancelled"


def test_cancel_after_approval_reports_already_approved(
    simplefi: FakeSimpleFI, client
) -> None:
    payment_id = simplefi.add_payment_request(status="approved")
    assert client.cancel_payment_request(payment_id) == CancelOutcome.ALREADY_APPROVED


def test_unknown_resources_fail_without_network_or_waiting(
    simplefi: FakeSimpleFI, client
) -> None:
    with pytest.raises(RetryError):
        client.get_installment_plan_status("does-not-exist")
    assert len(simplefi.calls("GET", "/installment_plans/does-not-exist")) == 3


def test_fail_next_injects_one_error(simplefi: FakeSimpleFI, client) -> None:
    payment_id = simplefi.add_payment_request()
    simplefi.fail_next("PUT", "/payment_requests", status_code=503)
    with pytest.raises(httpx.HTTPStatusError):
        client.cancel_payment_request(payment_id)
    assert client.cancel_payment_request(payment_id) == CancelOutcome.CANCELED
