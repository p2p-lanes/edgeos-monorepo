"""Every path that approves an application fee moves the application on.

A fee approved by the webhook, the sweeper, the portal return confirmation,
the fee-creation sync, the supersede race guard or a backoffice update must
leave the application out of PENDING_FEE with the fee granted as credit. The
application status email is sent once, by the call that performed the
transition, no matter which paths observe the same approval afterwards.
"""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.approval_strategy.models import ApprovalStrategies
from app.api.approval_strategy.schemas import ApprovalStrategyType
from app.api.human.models import Humans
from app.api.payment.crud import payments_crud
from app.api.payment.fee_approval import apply_fee_approval, approve_fee_payment
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentSource, PaymentStatus, PaymentType
from app.api.popup.models import Popups
from app.api.shared.enums import SaleType
from app.api.tenant.models import Tenants
from app.core.redis import WebhookClaim
from app.core.security import create_access_token
from app.services.pending_payment_sweeper import _reconcile_candidate
from app.services.simplefi.amounts import payment_request_charged_amount
from tests._flow_helpers import application_flow_id
from tests._simplefi import TEST_SIMPLEFI_API_KEY
from tests.api.payment.test_simplefi_webhook_verification import _payment_request

WEBHOOK_PATH = "/api/v1/payments/webhook/simplefi"
FEE_AMOUNT = Decimal("80.00")


class FeeProvider:
    """SimpleFI double: the fee's payment request is approved remotely."""

    def __init__(self, external_id: str) -> None:
        self.external_id = external_id
        self.record = _payment_request(external_id, amount=float(FEE_AMOUNT))

    def get_payment_request(self, payment_request_id: str) -> dict[str, Any]:
        assert payment_request_id == self.external_id
        return self.record

    def get_payment_request_status(self, payment_request_id: str) -> Any:
        assert payment_request_id == self.external_id
        return SimpleNamespace(
            id=payment_request_id,
            status="approved",
            paid_installments_count=None,
            amount_charged=payment_request_charged_amount(self.record),
        )


@pytest.fixture
def fee(db: Session, tenant_a: Tenants, monkeypatch: pytest.MonkeyPatch):
    popup = Popups(
        tenant_id=tenant_a.id,
        name=f"Fee Paths {uuid.uuid4().hex[:6]}",
        slug=f"fee-paths-{uuid.uuid4().hex[:6]}",
        sale_type=SaleType.application.value,
        status="active",
        currency="USD",
        requires_application_fee=True,
        application_fee_amount=FEE_AMOUNT,
        simplefi_api_key=TEST_SIMPLEFI_API_KEY,
    )
    db.add(popup)
    db.flush()
    human = Humans(
        tenant_id=tenant_a.id,
        email=f"fee-paths-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Fee",
        last_name="Paths",
    )
    db.add(human)
    db.flush()
    application = Applications(
        sales_flow_id=application_flow_id(db, popup.id),
        tenant_id=tenant_a.id,
        popup_id=popup.id,
        human_id=human.id,
        status=ApplicationStatus.PENDING_FEE.value,
        credit=Decimal("0"),
        fee_credit_granted=False,
    )
    db.add(application)
    db.flush()
    payment = Payments(
        tenant_id=tenant_a.id,
        application_id=application.id,
        popup_id=popup.id,
        buyer_human_id=human.id,
        sales_flow_id=application.sales_flow_id,
        payment_type=PaymentType.APPLICATION_FEE.value,
        status=PaymentStatus.PENDING.value,
        amount=FEE_AMOUNT,
        currency="USD",
        source=PaymentSource.SIMPLEFI.value,
        external_id=uuid.uuid4().hex[:24],
        checkout_url="https://simplefi.test/checkout",
    )
    db.add(payment)
    db.commit()

    provider = FeeProvider(payment.external_id)
    for target in (
        "app.services.simplefi.get_simplefi_client",
        "app.services.pending_payment_sweeper.get_simplefi_client",
    ):
        monkeypatch.setattr(target, lambda _key: provider)
    # Every delivery reaches the handler: the database is the idempotency guard.
    monkeypatch.setattr(
        "app.core.redis.webhook_cache.claim",
        lambda _fingerprint: (WebhookClaim.ACQUIRED, "token"),
    )
    status_email = AsyncMock()
    monkeypatch.setattr(
        "app.services.email_helpers.send_application_status_email", status_email
    )
    human_headers = {
        "Authorization": f"Bearer {create_access_token(subject=human.id, token_type='human')}",
        "X-Tenant-Id": str(tenant_a.id),
    }
    return SimpleNamespace(
        tenant=tenant_a,
        payment_id=payment.id,
        application_id=application.id,
        external_id=payment.external_id,
        status_email=status_email,
        human_headers=human_headers,
        provider=provider,
    )


def _webhook(client: TestClient, fee):
    return client.post(
        WEBHOOK_PATH,
        json={
            "id": f"evt-{uuid.uuid4().hex[:8]}",
            "event_type": "new_payment",
            "entity_type": "payment_request",
            "entity_id": fee.external_id,
            "data": {"payment_request": fee.provider.record, "new_payment": None},
        },
    )


def _approve(path: str, client: TestClient, db: Session, fee, admin_token: str):
    if path == "webhook":
        assert _webhook(client, fee).status_code == 200
    elif path == "sweeper":
        payment = db.get(Payments, fee.payment_id)
        assert asyncio.run(_reconcile_candidate(db, payment)) == "approved_reconciled"
    elif path == "portal_confirm":
        response = client.post(
            f"/api/v1/payments/my/{fee.payment_id}/confirm",
            headers=fee.human_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "approved"
    elif path == "fee_creation_sync":
        response = client.post(
            "/api/v1/payments/my/application-fee",
            json={"application_id": str(fee.application_id)},
            headers=fee.human_headers,
        )
        assert response.status_code == 409, response.text
        assert "already been paid" in response.json()["detail"]
    elif path == "backoffice":
        response = client.patch(
            f"/api/v1/payments/{fee.payment_id}",
            json={"status": "approved"},
            headers={
                "Authorization": f"Bearer {admin_token}",
                "X-Tenant-Id": str(fee.tenant.id),
            },
        )
        assert response.status_code == 200, response.text
    elif path == "supersede":
        payment = db.get(Payments, fee.payment_id)
        payments_crud._reconcile_approved(db, payment)
    else:  # pragma: no cover
        raise AssertionError(path)


def _state(db: Session, fee) -> tuple[Payments, Applications]:
    db.expire_all()
    payment = db.get(Payments, fee.payment_id)
    application = db.get(Applications, fee.application_id)
    assert payment is not None and application is not None
    return payment, application


@pytest.mark.parametrize(
    "uncertainty", ["timeout", "unknown", "empty", "null", "missing_id"]
)
def test_uncertain_fee_status_preserves_pending_payment(
    client: TestClient,
    db: Session,
    fee,
    monkeypatch: pytest.MonkeyPatch,
    uncertainty: str,
):
    payment, _ = _state(db, fee)
    if uncertainty == "missing_id":
        payment.external_id = None
        db.add(payment)
        db.commit()

    original_reference = payment.external_id
    original_checkout = payment.checkout_url
    original_amount = payment.amount

    lookup = Mock(
        side_effect=TimeoutError("provider unavailable")
        if uncertainty == "timeout"
        else None,
        return_value=SimpleNamespace(
            status={"null": None, "empty": ""}.get(uncertainty, "unknown")
        ),
    )
    create = Mock(side_effect=AssertionError("must not create a replacement fee"))
    monkeypatch.setattr(fee.provider, "get_payment_request_status", lookup)
    monkeypatch.setattr(fee.provider, "create_payment", create, raising=False)

    # Retrying an uncertain request must not erase the only record of a
    # potentially payable/paid provider request, or create another one.
    for _ in range(2):
        response = client.post(
            "/api/v1/payments/my/application-fee",
            json={"application_id": str(fee.application_id)},
            headers=fee.human_headers,
        )
        assert response.status_code == 503, response.text
        assert "do not pay again" in response.json()["detail"]
        payment, application = _state(db, fee)
        assert payment.status == PaymentStatus.PENDING.value
        assert payment.external_id == original_reference
        assert payment.checkout_url == original_checkout
        assert payment.amount == original_amount
        assert application.status == ApplicationStatus.PENDING_FEE.value
        assert application.credit == Decimal("0")
        assert not application.fee_credit_granted
        payments = db.exec(
            select(Payments).where(Payments.application_id == fee.application_id)
        ).all()
        assert [item.id for item in payments] == [fee.payment_id]

    create.assert_not_called()
    if uncertainty == "missing_id":
        lookup.assert_not_called()
    fee.status_email.assert_not_called()


@pytest.mark.parametrize(
    ("path", "sends_email"),
    [
        ("webhook", True),
        ("sweeper", True),
        ("portal_confirm", True),
        ("fee_creation_sync", True),
        ("backoffice", True),
        # Synchronous race guard: it transitions but cannot send email.
        ("supersede", False),
    ],
)
def test_fee_approval_moves_application_out_of_pending_fee(
    path: str,
    sends_email: bool,
    client: TestClient,
    db: Session,
    fee,
    admin_token_tenant_a: str,
) -> None:
    _approve(path, client, db, fee, admin_token_tenant_a)

    payment, application = _state(db, fee)
    assert payment.status == PaymentStatus.APPROVED.value
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert application.fee_credit_granted is True
    assert fee.status_email.await_count == (1 if sends_email else 0)
    if sends_email:
        assert fee.status_email.await_args.kwargs["status_before"] == (
            ApplicationStatus.PENDING_FEE.value
        )

    # A later webhook for the same charge is a no-op: no second transition,
    # credit or email.
    assert _webhook(client, fee).status_code == 200
    payment, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == (1 if sends_email else 0)

    # No second fee checkout was opened.
    fee_payments = db.exec(
        select(Payments).where(
            Payments.application_id == fee.application_id,
            Payments.payment_type == PaymentType.APPLICATION_FEE.value,
        )
    ).all()
    assert len(fee_payments) == 1


def test_webhook_repairs_application_left_in_pending_fee(
    client: TestClient, db: Session, fee
) -> None:
    """An approved fee whose application never left PENDING_FEE is repaired."""
    payment = db.get(Payments, fee.payment_id)
    payment.status = PaymentStatus.APPROVED.value
    db.add(payment)
    db.commit()

    assert _webhook(client, fee).status_code == 200
    assert _webhook(client, fee).status_code == 200

    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == 1


def test_sweeper_after_webhook_sends_no_second_email(
    client: TestClient, db: Session, fee
) -> None:
    assert _webhook(client, fee).status_code == 200
    payment = db.get(Payments, fee.payment_id)
    # A sweeper run that loaded the payment while it was still pending.
    asyncio.run(_reconcile_candidate(db, payment))

    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == 1


def test_webhook_fee_moves_application_to_review_under_a_review_strategy(
    client: TestClient, db: Session, fee
) -> None:
    """PENDING_FEE → IN_REVIEW, then the flow's strategy decides (here: review)."""
    db.add(
        ApprovalStrategies(
            tenant_id=fee.tenant.id,
            popup_id=db.get(Applications, fee.application_id).popup_id,
            sales_flow_id=db.get(Applications, fee.application_id).sales_flow_id,
            strategy_type=ApprovalStrategyType.ANY_REVIEWER,
        )
    )
    db.commit()

    assert _webhook(client, fee).status_code == 200

    payment, application = _state(db, fee)
    assert payment.status == PaymentStatus.APPROVED.value
    assert application.status == ApplicationStatus.IN_REVIEW.value
    # Credit is granted on acceptance, not while the application is in review.
    assert application.fee_credit_granted is False
    assert fee.status_email.await_count == 1
    assert fee.status_email.await_args.kwargs["status_before"] == (
        ApplicationStatus.PENDING_FEE.value
    )


def test_webhook_replay_sends_no_second_transition_or_email(
    client: TestClient, db: Session, fee
) -> None:
    for _ in range(3):
        assert _webhook(client, fee).status_code == 200

    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == 1


@pytest.mark.parametrize(
    "application_status",
    [
        ApplicationStatus.IN_REVIEW.value,
        ApplicationStatus.ACCEPTED.value,
        ApplicationStatus.WITHDRAWN.value,
    ],
)
def test_application_no_longer_pending_fee_is_left_untouched(
    application_status: str, client: TestClient, db: Session, fee
) -> None:
    application = db.get(Applications, fee.application_id)
    application.status = application_status
    db.add(application)
    db.commit()

    assert _webhook(client, fee).status_code == 200

    payment, application = _state(db, fee)
    assert payment.status == PaymentStatus.APPROVED.value
    assert application.status == application_status
    assert application.credit == Decimal("0")
    assert fee.status_email.await_count == 0


def test_repeated_fee_approval_transitions_once(db: Session, fee) -> None:
    first = asyncio.run(approve_fee_payment(db, fee.payment_id))
    second = asyncio.run(approve_fee_payment(db, fee.payment_id))

    assert first.application_transitioned is True
    assert second.application_transitioned is False
    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == 1


def test_concurrent_fee_approvals_transition_once(
    db: Session, test_engine, fee
) -> None:
    """Two paths approving the same fee at once: one transition, one email."""
    ready = Barrier(2)

    def approve() -> bool:
        with Session(test_engine) as session:
            ready.wait(timeout=10)
            result = asyncio.run(approve_fee_payment(session, fee.payment_id))
            return result.application_transitioned

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [f.result(timeout=30) for f in [pool.submit(approve) for _ in "ab"]]

    assert sorted(outcomes) == [False, True]
    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert application.credit == FEE_AMOUNT
    assert fee.status_email.await_count == 1


def test_regular_payments_do_not_use_fee_approval(
    db: Session, fee, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pass purchases keep their own approval (tickets, confirmation email)."""
    payment = db.get(Payments, fee.payment_id)
    payment.payment_type = PaymentType.PASS_PURCHASE.value
    db.add(payment)
    db.commit()

    # The shared fee approval refuses non-fee payments.
    with pytest.raises(ValueError):
        apply_fee_approval(db, fee.payment_id)
    db.rollback()

    # The sweeper and the supersede guard route them to approve_payment.
    async def no_fee_approval(*_args, **_kwargs):
        raise AssertionError("fee approval used for a regular payment")

    monkeypatch.setattr(
        "app.services.pending_payment_sweeper.approve_fee_payment", no_fee_approval
    )
    approved: list[uuid.UUID] = []

    def fake_approve(_session, payment_id, **_kwargs):
        approved.append(payment_id)
        return db.get(Payments, payment_id)

    monkeypatch.setattr(payments_crud, "approve_payment", fake_approve)
    payment = db.get(Payments, fee.payment_id)
    assert asyncio.run(_reconcile_candidate(db, payment)) == "approved_reconciled"
    payments_crud._reconcile_approved(db, payment)

    assert approved == [fee.payment_id, fee.payment_id]
    _, application = _state(db, fee)
    assert application.status == ApplicationStatus.PENDING_FEE.value
    assert fee.status_email.await_count == 0


SURCHARGED = Decimal("83.60")


def _card_surcharge(fee) -> None:
    fee.provider.record["card_payment"] = {
        "provider": "stripe",
        "status": "correct",
        "coin": "USD",
        "price_details": {
            "currency": "USD",
            "final_amount": float(SURCHARGED),
            "rate": 1.0,
        },
    }


@pytest.mark.parametrize(
    "path", ["portal_confirm", "sweeper", "webhook", "fee_creation_sync"]
)
def test_fee_approval_records_card_surcharge_final_amount(
    path: str, client: TestClient, db: Session, fee, admin_token_tenant_a: str
) -> None:
    _card_surcharge(fee)

    _approve(path, client, db, fee, admin_token_tenant_a)

    payment, application = _state(db, fee)
    assert payment.status == PaymentStatus.APPROVED.value
    assert payment.amount_charged == SURCHARGED
    assert application.status == ApplicationStatus.ACCEPTED.value
    assert fee.status_email.await_count == 1

    # A later webhook for the same charge keeps the recorded value.
    assert _webhook(client, fee).status_code == 200
    payment, _ = _state(db, fee)
    assert payment.amount_charged == SURCHARGED
    assert fee.status_email.await_count == 1


def test_webhook_replay_fills_missing_fee_amount_charged_only(
    client: TestClient, db: Session, fee
) -> None:
    """The "unchanged" replay fills a missing charged amount, never rewrites it."""
    payment = db.get(Payments, fee.payment_id)
    payment.status = PaymentStatus.APPROVED.value
    db.add(payment)
    db.commit()
    _card_surcharge(fee)

    assert _webhook(client, fee).status_code == 200
    payment, _ = _state(db, fee)
    assert payment.amount_charged == SURCHARGED

    fee.provider.record["card_payment"]["price_details"]["final_amount"] = 99.0
    assert _webhook(client, fee).status_code == 200
    payment, _ = _state(db, fee)
    assert payment.amount_charged == SURCHARGED
