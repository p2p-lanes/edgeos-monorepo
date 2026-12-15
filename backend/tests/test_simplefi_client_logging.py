"""Provider response payloads must never reach the logs.

SimpleFI responses can include buyer emails, names and card metadata. The
client logs only the method, the endpoint path (without query string), the
status code and the resource id.
"""

import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from loguru import logger
from tenacity import RetryError, stop_after_attempt, wait_none

import app.services.simplefi.client as client_module
from app.api.payment.crud import payments_crud
from app.services.simplefi.client import SimpleFIClient

BUYER_EMAIL = "buyer.private@example.com"
BUYER_NAME = "Private Buyer Name"


@pytest.fixture
def captured_logs():
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), level="DEBUG")
    yield messages
    logger.remove(sink_id)


def _install_transport(monkeypatch, handler) -> None:
    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(client_module.httpx, "Client", client_factory)


def _provider_body(status: str = "approved") -> dict:
    return {
        "id": "pr-123",
        "status": status,
        "user_email": BUYER_EMAIL,
        "customer": {"name": BUYER_NAME, "email": BUYER_EMAIL},
        "card_payment": {"last4": "4242", "holder": BUYER_NAME},
    }


def _assert_no_personal_data(messages: list[str]) -> None:
    joined = "\n".join(messages)
    assert BUYER_EMAIL not in joined
    assert BUYER_NAME not in joined
    assert "4242" not in joined
    assert "user_email" not in joined


def test_make_request_logs_metadata_not_body(monkeypatch, captured_logs) -> None:
    _install_transport(
        monkeypatch, lambda _request: httpx.Response(200, json=_provider_body())
    )

    data = SimpleFIClient("test-key")._make_request(
        "GET", "/payment_requests/pr-123?email=" + BUYER_EMAIL
    )

    assert data["user_email"] == BUYER_EMAIL  # callers still get the full payload
    _assert_no_personal_data(captured_logs)
    assert any(
        "SimpleFI GET /payment_requests/pr-123 -> 200 id=pr-123" in m
        for m in captured_logs
    )


def test_make_request_error_does_not_log_body(monkeypatch, captured_logs) -> None:
    _install_transport(
        monkeypatch,
        lambda _request: httpx.Response(422, json=_provider_body("rejected")),
    )
    single_attempt = SimpleFIClient._make_request.retry_with(
        stop=stop_after_attempt(1), wait=wait_none()
    )

    with pytest.raises(RetryError):
        single_attempt(SimpleFIClient("test-key"), "POST", "/payment_requests", {})

    _assert_no_personal_data(captured_logs)
    assert any("SimpleFI POST /payment_requests -> 422" in m for m in captured_logs)


def test_non_retrying_request_logs_path_without_query(
    monkeypatch, captured_logs
) -> None:
    _install_transport(
        monkeypatch, lambda _request: httpx.Response(200, json=_provider_body())
    )

    SimpleFIClient("test-key")._non_retrying_request(
        "PUT", "/installment_plans/plan-1/cancel?email=" + BUYER_EMAIL
    )

    _assert_no_personal_data(captured_logs)
    assert any(
        "SimpleFI PUT /installment_plans/plan-1/cancel -> 200" in m
        for m in captured_logs
    )


def test_unaccepted_application_refusal_logs_warning_without_personal_data() -> None:
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="DEBUG")
    application = SimpleNamespace(
        id="app-1",
        status="in review",
        human_id="human-1",
        human=SimpleNamespace(email=BUYER_EMAIL),
    )

    try:
        with pytest.raises(HTTPException) as exc_info:
            payments_crud._validate_application(application)
    finally:
        logger.remove(sink_id)

    assert exc_info.value.status_code == 403
    messages = [r["message"] for r in records]
    _assert_no_personal_data(messages)
    refusals = [r for r in records if "app-1" in r["message"]]
    assert len(refusals) == 1
    # An expected 403 must stay below ERROR so it never becomes an error event.
    assert refusals[0]["level"].name == "WARNING"
    assert "in review" in refusals[0]["message"]
    assert "human-1" not in refusals[0]["message"]


def test_unavailable_products_refusal_logs_warning() -> None:
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="DEBUG")
    application = SimpleNamespace(id="app-1", popup_id="popup-1")
    session = SimpleNamespace(exec=lambda _statement: SimpleNamespace(all=lambda: []))
    requested = [SimpleNamespace(product_id=uuid.uuid4())]

    try:
        with pytest.raises(HTTPException) as exc_info:
            payments_crud._validate_products(session, requested, application)
    finally:
        logger.remove(sink_id)

    assert exc_info.value.status_code == 400
    refusals = [r for r in records if "not available" in r["message"]]
    assert len(refusals) == 1
    assert refusals[0]["level"].name == "WARNING"
