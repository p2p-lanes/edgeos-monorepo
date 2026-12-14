"""SimpleFI webhook processing is retry-safe.

The database is the source of truth for idempotency: every handler locks the
payment row and no-ops when the event was already applied. The webhook cache
is only a short processing lock that is released when processing fails, so
the provider's retries are processed instead of being acknowledged as
duplicates.
"""

import asyncio
import importlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import pytest
import redis
from fastapi import HTTPException
from loguru import logger
from sqlmodel import Session, col, select

from app.api.attendee.models import AttendeeProducts
from app.api.audit_log.constants import AuditAction, AuditEntityType
from app.api.audit_log.models import AuditLog
from app.api.human.models import Humans
from app.api.payment.crud import payments_crud
from app.api.payment.models import PaymentInstallments, PaymentProducts, Payments
from app.api.payment.router import (
    _handle_regular_payment,
    _process_webhook_once,
    confirm_my_payment,
)
from app.api.payment.schemas import PaymentStatus, SimpleFIWebhookPayload
from app.api.product.models import Products
from app.api.shared.enums import UserRole
from app.api.user.models import Users
from app.core import redis as redis_module
from app.core.redis import WebhookCache, WebhookClaim
from app.services import payment_notifications
from app.services.email import EmailService
from tests.api.payment.test_purchase_confirmation_events import (
    confirmed_purchase,  # noqa: F401
)
from tests.api.payment.test_simplefi_webhook_verification import (
    MERCHANT,
    FakeProvider,
    _payment_request,
)

WEBHOOK_PATH = "/api/v1/payments/webhook/simplefi"
payment_router = importlib.import_module("app.api.payment.router")


def _hex_id() -> str:
    return uuid.uuid4().hex[:24]


def _payment_body(
    event_type: str, pr_id: str, *, status: str = "approved", plan_id: str | None = None
) -> dict[str, Any]:
    return {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": event_type,
        "entity_type": "payment_request",
        "entity_id": pr_id,
        "data": {
            "payment_request": _payment_request(pr_id, status=status, plan_id=plan_id),
            "new_payment": None,
        },
    }


def _plan(plan_id: str, status: str, *, paid: int, total: int = 3) -> dict[str, Any]:
    return {
        "id": plan_id,
        "merchant_id": MERCHANT,
        "status": status,
        "paid_installments_count": paid,
        "number_of_installments": total,
        "user_email": "buyer@example.invalid",
    }


def _plan_body(event_type: str, plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"evt-{uuid.uuid4().hex[:8]}",
        "event_type": event_type,
        "entity_type": "installment_plan",
        "entity_id": plan["id"],
        "data": {"installment_plan": plan},
    }


@pytest.fixture
def purchase(request, db: Session, monkeypatch: pytest.MonkeyPatch):
    """A pending one-shot purchase with a fake SimpleFI and a working cache.

    ``confirmed_purchase`` bypasses the webhook cache; restore the real one
    (in-process fallback unless Redis is reachable) so tests exercise it.
    """
    payment_id, line_id, events, _, _ = request.getfixturevalue("confirmed_purchase")
    monkeypatch.setattr(redis_module, "webhook_cache", WebhookCache())
    provider = FakeProvider()
    monkeypatch.setattr(
        "app.services.simplefi.get_simplefi_client", lambda _k: provider
    )
    payment = db.get(Payments, payment_id)
    assert payment is not None and payment.external_id
    provider.payment_requests[payment.external_id] = _payment_request(
        payment.external_id
    )
    return SimpleNamespace(
        payment_id=payment_id,
        external_id=payment.external_id,
        line_id=line_id,
        events=events,
        provider=provider,
    )


def _bypass_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every delivery reaches the handler: proves the database is the guard."""
    monkeypatch.setattr(
        redis_module.webhook_cache,
        "claim",
        lambda _fingerprint: (WebhookClaim.ACQUIRED, "token"),
    )


def _emails() -> int:
    return payment_notifications._send_payment_confirmed_email.await_count  # type: ignore[attr-defined]


def _tickets(db: Session, line_id: uuid.UUID) -> int:
    return len(
        db.exec(
            select(AttendeeProducts).where(
                AttendeeProducts.payment_product_id == line_id
            )
        ).all()
    )


def _status(db: Session, payment_id: uuid.UUID) -> str:
    db.expire_all()
    payment = db.get(Payments, payment_id)
    assert payment is not None
    return payment.status


def _review_entries(db: Session, payment_id: uuid.UUID) -> list[AuditLog]:
    db.expire_all()
    return list(
        db.exec(
            select(AuditLog).where(
                AuditLog.action == AuditAction.PAYMENT_APPROVAL_NEEDS_REVIEW,
                col(AuditLog.entity_id) == payment_id,
            )
        ).all()
    )


# ---------------------------------------------------------------------------
# Failures are retried, never acknowledged
# ---------------------------------------------------------------------------


def test_failed_processing_is_retried(client, db, purchase, monkeypatch) -> None:
    real_approve = payments_crud.approve_payment
    calls = {"n": 0}

    def flaky_approve(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database went away")
        return real_approve(*args, **kwargs)

    monkeypatch.setattr(payments_crud, "approve_payment", flaky_approve)
    body = _payment_body("new_payment", purchase.external_id)

    failed = client.post(WEBHOOK_PATH, json=body)
    assert failed.status_code == 503
    assert "database" not in failed.text
    assert _status(db, purchase.payment_id) == PaymentStatus.PENDING.value

    retried = client.post(WEBHOOK_PATH, json=body)
    assert retried.status_code == 200, retried.text
    assert retried.json() == {"message": "Payment status updated successfully"}
    assert _status(db, purchase.payment_id) == PaymentStatus.APPROVED.value
    assert _tickets(db, purchase.line_id) == 1
    assert _emails() == 1

    # Only a committed delivery is remembered as processed.
    again = client.post(WEBHOOK_PATH, json=body)
    assert again.json() == {"message": "Webhook already processed"}
    assert calls["n"] == 2


def test_rejected_processing_is_retried(client, db, purchase, monkeypatch) -> None:
    """A 4xx raised mid-processing also leaves the event retryable."""

    real_reconcile = payments_crud._reconcile_payment_fulfillment
    blocked = {"value": True}

    def reconcile(*args, **kwargs):
        if blocked["value"]:
            raise HTTPException(status_code=422, detail="Recipient limit reached")
        return real_reconcile(*args, **kwargs)

    monkeypatch.setattr(payments_crud, "_reconcile_payment_fulfillment", reconcile)
    body = _payment_body("new_payment", purchase.external_id)
    assert client.post(WEBHOOK_PATH, json=body).status_code == 422
    assert _status(db, purchase.payment_id) == PaymentStatus.PENDING.value

    blocked["value"] = False
    retried = client.post(WEBHOOK_PATH, json=body)
    assert retried.status_code == 200, retried.text
    assert _status(db, purchase.payment_id) == PaymentStatus.APPROVED.value


def test_event_in_progress_asks_provider_to_retry() -> None:
    cache = WebhookCache()
    claim, _token = cache.claim("simplefi:new_payment:busy")
    assert claim == WebhookClaim.ACQUIRED

    async def never_called() -> dict:
        raise AssertionError("must not process an event in progress")

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            _process_webhook_once(
                "simplefi:new_payment:busy", never_called, cache, db=None
            )
        )
    assert exc.value.status_code == 409


# ---------------------------------------------------------------------------
# Concurrency: one approval, one ticket, one email
# ---------------------------------------------------------------------------


def _locking_after(monkeypatch: pytest.MonkeyPatch, ready: Barrier) -> None:
    """Make webhook handlers wait for the other party right before the lock."""
    real_lock = payment_router._lock_payment

    def lock_after_barrier(db, payment):
        ready.wait(timeout=10)
        real_lock(db, payment)

    monkeypatch.setattr(payment_router, "_lock_payment", lock_after_barrier)


def test_concurrent_duplicate_webhooks_approve_once(
    db, test_engine, purchase, monkeypatch
) -> None:
    ready = Barrier(2)
    _locking_after(monkeypatch, ready)
    payload = SimpleFIWebhookPayload(
        **_payment_body("new_payment", purchase.external_id)
    )

    def deliver() -> dict:
        with Session(test_engine) as session:
            return asyncio.run(_handle_regular_payment(payload, session))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            f.result(timeout=30) for f in [pool.submit(deliver) for _ in range(2)]
        ]

    assert sorted(r["message"] for r in results) == [
        "Payment status unchanged",
        "Payment status updated successfully",
    ]
    assert _status(db, purchase.payment_id) == PaymentStatus.APPROVED.value
    assert _tickets(db, purchase.line_id) == 1
    assert _emails() == 1
    assert dict(purchase.events) == {
        "meta": [purchase.payment_id],
        "ga4": [purchase.payment_id],
    }


def test_concurrent_webhook_and_return_confirmation_approve_once(
    db, test_engine, purchase, monkeypatch
) -> None:
    ready = Barrier(2)
    _locking_after(monkeypatch, ready)

    def status_after_barrier(payment_request_id: str):
        ready.wait(timeout=10)
        return SimpleNamespace(
            id=payment_request_id, status="approved", amount_charged=None
        )

    purchase.provider.get_payment_request_status = status_after_barrier
    payload = SimpleFIWebhookPayload(
        **_payment_body("new_payment", purchase.external_id)
    )
    human_id = db.get(Payments, purchase.payment_id).buyer_human_id

    def deliver_webhook() -> str:
        with Session(test_engine) as session:
            return asyncio.run(_handle_regular_payment(payload, session))["message"]

    def confirm_return() -> str:
        with Session(test_engine) as session:
            human = session.get(Humans, human_id)
            result = asyncio.run(
                confirm_my_payment(purchase.payment_id, session, human)
            )
            return result.status.value

    with ThreadPoolExecutor(max_workers=2) as pool:
        webhook = pool.submit(deliver_webhook)
        confirm = pool.submit(confirm_return)
        assert confirm.result(timeout=30) == PaymentStatus.APPROVED.value
        assert webhook.result(timeout=30) in {
            "Payment status unchanged",
            "Payment status updated successfully",
        }

    assert _status(db, purchase.payment_id) == PaymentStatus.APPROVED.value
    assert _tickets(db, purchase.line_id) == 1
    assert _emails() == 1
    assert dict(purchase.events) == {
        "meta": [purchase.payment_id],
        "ga4": [purchase.payment_id],
    }


# ---------------------------------------------------------------------------
# Duplicate deliveries are no-ops in the database (cache bypassed)
# ---------------------------------------------------------------------------


def test_duplicate_regular_payment_is_noop(client, db, purchase, monkeypatch) -> None:
    _bypass_cache(monkeypatch)
    body = _payment_body("new_payment", purchase.external_id)
    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Payment status updated successfully"
    }
    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Payment status unchanged"
    }
    assert _tickets(db, purchase.line_id) == 1
    assert _emails() == 1


def test_duplicate_expiry_is_noop(client, db, purchase, monkeypatch) -> None:
    _bypass_cache(monkeypatch)
    purchase.provider.payment_requests[purchase.external_id] = _payment_request(
        purchase.external_id, status="expired"
    )
    body = _payment_body(
        "payment_request_expired", purchase.external_id, status="expired"
    )
    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Payment marked as expired"
    }
    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Payment status unchanged"
    }
    assert _status(db, purchase.payment_id) == PaymentStatus.EXPIRED.value


@pytest.fixture
def plan_purchase(db, purchase):
    """Turn the pending purchase into an installment plan."""
    plan_id = _hex_id()
    payment = db.get(Payments, purchase.payment_id)
    payment.external_id = plan_id
    payment.is_installment_plan = True
    db.add(payment)
    db.commit()
    purchase.plan_id = plan_id
    return purchase


def _installments(db: Session, payment_id: uuid.UUID) -> int:
    db.expire_all()
    return len(
        db.exec(
            select(PaymentInstallments).where(
                PaymentInstallments.payment_id == payment_id
            )
        ).all()
    )


def test_duplicate_installment_is_noop(client, db, plan_purchase, monkeypatch) -> None:
    _bypass_cache(monkeypatch)
    charge_id = _hex_id()
    plan_purchase.provider.payment_requests[charge_id] = _payment_request(
        charge_id, plan_id=plan_purchase.plan_id
    )
    body = _payment_body("new_payment", charge_id, plan_id=plan_purchase.plan_id)

    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Installment payment recorded"
    }
    assert client.post(WEBHOOK_PATH, json=body).json() == {
        "message": "Installment payment already recorded"
    }
    assert _installments(db, plan_purchase.payment_id) == 1
    assert _status(db, plan_purchase.payment_id) == PaymentStatus.APPROVED.value
    assert _tickets(db, plan_purchase.line_id) == 1
    assert _emails() == 1


@pytest.mark.parametrize(
    ("event_type", "status", "first", "duplicate"),
    [
        (
            "installment_plan_activated",
            "active",
            "Installment plan activated successfully",
            "Installment plan already activated",
        ),
        (
            "installment_plan_completed",
            "completed",
            "Installment plan payment approved successfully",
            "Installment plan completed - count synced",
        ),
        (
            "installment_plan_cancelled",
            "cancelled",
            "Installment plan cancelled successfully",
            "Payment already cancelled",
        ),
    ],
)
def test_duplicate_plan_event_is_noop(
    client, plan_purchase, monkeypatch, event_type, status, first, duplicate
) -> None:
    _bypass_cache(monkeypatch)
    plan = _plan(plan_purchase.plan_id, status, paid=3 if status == "completed" else 0)
    plan_purchase.provider.plans[plan_purchase.plan_id] = plan
    body = _plan_body(event_type, plan)

    assert client.post(WEBHOOK_PATH, json=body).json() == {"message": first}
    assert client.post(WEBHOOK_PATH, json=body).json() == {"message": duplicate}
    expected_emails = 1 if event_type == "installment_plan_completed" else 0
    assert _emails() == expected_emails


# ---------------------------------------------------------------------------
# A provider approval on a closed payment is recorded, never dropped
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "local_status",
    [PaymentStatus.EXPIRED, PaymentStatus.CANCELLED, PaymentStatus.REJECTED],
)
def test_late_approval_on_closed_payment_needs_review(
    client, db, purchase, local_status
) -> None:
    payment = db.get(Payments, purchase.payment_id)
    payment.status = local_status.value
    db.add(payment)
    db.commit()
    body = _payment_body("new_card_payment", purchase.external_id)

    response = client.post(WEBHOOK_PATH, json=body)
    assert response.status_code == 200, response.text
    assert response.json() == {"message": "Payment approval requires manual review"}

    assert _status(db, purchase.payment_id) == local_status.value
    assert _tickets(db, purchase.line_id) == 0
    assert _emails() == 0
    [entry] = _review_entries(db, purchase.payment_id)
    assert entry.entity_type == AuditEntityType.PAYMENT
    assert entry.tenant_id == payment.tenant_id
    assert entry.popup_id == payment.popup_id
    assert entry.actor_type == "system"
    assert entry.details["payment_status"] == local_status.value
    assert entry.details["external_payment_id"] == purchase.external_id
    assert entry.details["amount_charged"] == "100.0"
    assert "buyer" not in str(entry.details).lower()


def test_late_approval_review_entry_is_not_duplicated(
    client, db, purchase, monkeypatch
) -> None:
    _bypass_cache(monkeypatch)
    payment = db.get(Payments, purchase.payment_id)
    payment.status = PaymentStatus.EXPIRED.value
    db.add(payment)
    db.commit()
    body = _payment_body("new_payment", purchase.external_id)

    for _ in range(3):
        assert client.post(WEBHOOK_PATH, json=body).status_code == 200
    assert len(_review_entries(db, purchase.payment_id)) == 1


def test_late_installment_on_cancelled_plan_needs_review(
    client, db, plan_purchase
) -> None:
    payment = db.get(Payments, plan_purchase.payment_id)
    payment.status = PaymentStatus.CANCELLED.value
    db.add(payment)
    db.commit()
    charge_id = _hex_id()
    plan_purchase.provider.payment_requests[charge_id] = _payment_request(
        charge_id, plan_id=plan_purchase.plan_id
    )
    body = _payment_body("new_payment", charge_id, plan_id=plan_purchase.plan_id)

    response = client.post(WEBHOOK_PATH, json=body)
    assert response.json() == {"message": "Payment approval requires manual review"}
    assert _status(db, plan_purchase.payment_id) == PaymentStatus.CANCELLED.value
    assert _installments(db, plan_purchase.payment_id) == 0
    [entry] = _review_entries(db, plan_purchase.payment_id)
    assert entry.details["external_payment_id"] == charge_id


# ---------------------------------------------------------------------------
# WebhookCache: short processing lock, processed marker only after success
# ---------------------------------------------------------------------------


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    def exists(self, key: str) -> int:
        return int(key in self.data)

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    def eval(self, _script: str, _numkeys: int, key: str, token: str) -> int:
        if self.data.get(key) == token:
            del self.data[key]
            return 1
        return 0


class BrokenRedis:
    def __getattr__(self, _name: str):
        def fail(*_args, **_kwargs):
            raise redis.ConnectionError("down")

        return fail


@pytest.mark.parametrize("backend", ["redis", "memory"])
def test_cache_lock_lifecycle(monkeypatch, backend) -> None:
    fake = FakeRedis()
    monkeypatch.setattr(
        redis_module, "get_redis", lambda: fake if backend == "redis" else None
    )
    cache = WebhookCache(lock_ttl_seconds=60, done_ttl_seconds=3600)

    claim, token = cache.claim("evt")
    assert claim == WebhookClaim.ACQUIRED
    assert cache.claim("evt")[0] == WebhookClaim.IN_PROGRESS

    # A stale holder cannot release someone else's lock.
    cache.release("evt", "not-the-token")
    assert cache.claim("evt")[0] == WebhookClaim.IN_PROGRESS

    # Failure: released, nothing remembered, the retry processes again.
    cache.release("evt", token)
    claim, token = cache.claim("evt")
    assert claim == WebhookClaim.ACQUIRED

    cache.mark_done("evt", token)
    assert cache.claim("evt")[0] == WebhookClaim.DONE
    if backend == "redis":
        assert fake.ttls["webhook:lock:evt"] == 60
        assert fake.ttls["webhook:done:evt"] == 3600
        assert "webhook:lock:evt" not in fake.data


def test_cache_fails_open_when_redis_errors(monkeypatch) -> None:
    monkeypatch.setattr(redis_module, "get_redis", lambda: BrokenRedis())
    cache = WebhookCache()

    claim, token = cache.claim("evt")
    assert claim == WebhookClaim.ACQUIRED
    cache.release("evt", token)
    cache.mark_done("evt", token)
    assert cache.claim("evt")[0] == WebhookClaim.ACQUIRED


# ---------------------------------------------------------------------------
# Events EdgeOS does not process are acknowledged without verification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        _payment_body("payment_request_created", "6b0000000000000000000abd"),
        {"event_type": "something_new"},
    ],
    ids=["payment_request_created", "unknown"],
)
def test_unhandled_event_is_acknowledged_without_verification(
    client, monkeypatch, body
) -> None:
    def no_provider(_api_key):
        raise AssertionError("unhandled events must not reach the provider")

    monkeypatch.setattr("app.services.simplefi.get_simplefi_client", no_provider)

    response = client.post(WEBHOOK_PATH, json=body)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "message": f"Event type {body['event_type']} not handled"
    }


# ---------------------------------------------------------------------------
# Superadmin alert for a late approval: once, best-effort, no buyer data
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def smtp(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Capture outgoing SMTP deliveries instead of sending them (all tests)."""
    sent: list[dict[str, Any]] = []
    state = SimpleNamespace(sent=sent, fail=None)

    async def deliver(_self, *, to, subject, html_content, **_kwargs):
        if state.fail == "raise":
            raise ConnectionError("SMTP down")
        if state.fail == "refuse":
            return False, "SMTP refused"
        sent.append({"to": to, "subject": subject, "html": html_content})
        return True, None

    monkeypatch.setattr(EmailService, "_deliver_smtp", deliver)
    return state


def _superadmin_emails(db: Session) -> set[str]:
    return set(
        db.exec(
            select(Users.email).where(
                Users.role == UserRole.SUPERADMIN,
                Users.deleted == False,  # noqa: E712
            )
        ).all()
    )


def _close(db: Session, payment_id: uuid.UUID, status: PaymentStatus) -> Payments:
    payment = db.get(Payments, payment_id)
    payment.status = status.value
    db.add(payment)
    db.commit()
    return payment


def _alerts(smtp: SimpleNamespace) -> list[dict[str, Any]]:
    return [m for m in smtp.sent if "Payment needs review" in m["subject"]]


def test_late_approval_alerts_superadmins_once(
    client, db, purchase, monkeypatch, smtp, superadmin_user
) -> None:
    _bypass_cache(monkeypatch)
    payment = _close(db, purchase.payment_id, PaymentStatus.CANCELLED)
    body = _payment_body("new_card_payment", purchase.external_id)

    for _ in range(3):
        response = client.post(WEBHOOK_PATH, json=body)
        assert response.json() == {"message": "Payment approval requires manual review"}

    alerts = _alerts(smtp)
    recipients = _superadmin_emails(db)
    assert superadmin_user.email in recipients
    assert sorted(a["to"] for a in alerts) == sorted(recipients)
    html = alerts[0]["html"]
    for expected in (
        str(payment.id),
        payment.tenant.name,
        payment.popup.name,
        "cancelled",
        purchase.external_id,
        "new_card_payment",
        "100.0",
        "approve this payment",
        f"/payments?search={purchase.external_id}",
    ):
        assert expected in html, expected


@pytest.mark.usefixtures("superadmin_user")
def test_late_approval_alert_has_no_buyer_personal_data(
    client, db, purchase, smtp
) -> None:
    payment = _close(db, purchase.payment_id, PaymentStatus.EXPIRED)
    buyer = db.get(Humans, payment.buyer_human_id)
    attendees = [line.attendee for line in payment.products_snapshot]

    client.post(WEBHOOK_PATH, json=_payment_body("new_payment", purchase.external_id))

    [alert, *_] = _alerts(smtp)
    content = (alert["subject"] + alert["html"]).lower()
    personal = {
        buyer.email,
        f"{buyer.first_name} {buyer.last_name}",
        "private buyer",
        "buyer@example.invalid",
        *(a.email for a in attendees if a.email),
        *(a.name for a in attendees if a.name),
    }
    for value in personal:
        assert value.lower() not in content, value


@pytest.mark.usefixtures("superadmin_user")
def test_late_approval_without_superadmins_still_records(
    client, db, purchase, smtp
) -> None:
    _close(db, purchase.payment_id, PaymentStatus.EXPIRED)
    superadmins = db.exec(
        select(Users).where(
            Users.role == UserRole.SUPERADMIN,
            Users.deleted == False,  # noqa: E712
        )
    ).all()
    for user in superadmins:
        user.deleted = True
        db.add(user)
    db.commit()
    try:
        response = client.post(
            WEBHOOK_PATH, json=_payment_body("new_payment", purchase.external_id)
        )
    finally:
        for user in superadmins:
            user.deleted = False
            db.add(user)
        db.commit()

    assert response.status_code == 200
    assert response.json() == {"message": "Payment approval requires manual review"}
    assert len(_review_entries(db, purchase.payment_id)) == 1
    assert _alerts(smtp) == []


@pytest.mark.usefixtures("superadmin_user")
@pytest.mark.parametrize("failure", ["raise", "refuse"])
def test_smtp_failure_does_not_change_webhook_response(
    client, db, purchase, smtp, failure
) -> None:
    _close(db, purchase.payment_id, PaymentStatus.REJECTED)
    smtp.fail = failure

    response = client.post(
        WEBHOOK_PATH, json=_payment_body("new_payment", purchase.external_id)
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Payment approval requires manual review"}
    assert len(_review_entries(db, purchase.payment_id)) == 1
    assert _status(db, purchase.payment_id) == PaymentStatus.REJECTED.value


# ---------------------------------------------------------------------------
# A payment closed by the provider leaves one audit entry (no buyer data)
# ---------------------------------------------------------------------------


def _closure_entries(db: Session, payment_id: uuid.UUID, action: str) -> list[AuditLog]:
    db.expire_all()
    return list(
        db.exec(
            select(AuditLog).where(
                AuditLog.action == action,
                col(AuditLog.entity_id) == payment_id,
            )
        ).all()
    )


def _assert_scoped_system_entry(entry: AuditLog, payment: Payments) -> None:
    assert entry.entity_type == AuditEntityType.PAYMENT
    assert entry.tenant_id == payment.tenant_id
    assert entry.popup_id == payment.popup_id
    assert entry.actor_type == "system"
    assert entry.actor_email is None
    assert entry.details["provider"] == "SimpleFI"
    assert "buyer" not in str(entry.details).lower()
    assert "@" not in str(entry.details)


def test_expiry_webhook_records_audit_entry_once(
    client, db, purchase, monkeypatch
) -> None:
    _bypass_cache(monkeypatch)
    purchase.provider.payment_requests[purchase.external_id] = _payment_request(
        purchase.external_id, status="expired"
    )
    body = _payment_body(
        "payment_request_expired", purchase.external_id, status="expired"
    )

    for _ in range(3):
        assert client.post(WEBHOOK_PATH, json=body).status_code == 200

    assert _status(db, purchase.payment_id) == PaymentStatus.EXPIRED.value
    [entry] = _closure_entries(
        db, purchase.payment_id, AuditAction.PAYMENT_EXPIRED_BY_PROVIDER
    )
    _assert_scoped_system_entry(entry, db.get(Payments, purchase.payment_id))
    assert entry.details["previous_status"] == PaymentStatus.PENDING.value
    assert entry.details["event_type"] == "payment_request_expired"
    assert entry.details["external_id"] == purchase.external_id
    assert entry.details["provider_status"] == "expired"


@pytest.mark.parametrize(
    "local_status", [PaymentStatus.CANCELLED, PaymentStatus.REJECTED]
)
def test_expiry_webhook_on_closed_payment_records_nothing(
    client, db, purchase, local_status
) -> None:
    payment = db.get(Payments, purchase.payment_id)
    payment.status = local_status.value
    db.add(payment)
    db.commit()
    purchase.provider.payment_requests[purchase.external_id] = _payment_request(
        purchase.external_id, status="expired"
    )
    body = _payment_body(
        "payment_request_expired", purchase.external_id, status="expired"
    )

    assert client.post(WEBHOOK_PATH, json=body).status_code == 200
    assert _status(db, purchase.payment_id) == local_status.value
    assert (
        _closure_entries(
            db, purchase.payment_id, AuditAction.PAYMENT_EXPIRED_BY_PROVIDER
        )
        == []
    )


def test_regular_payment_not_approved_records_expiry(db, purchase) -> None:
    body = _payment_body("new_payment", purchase.external_id, status="canceled")
    payload = SimpleFIWebhookPayload(**body)

    for _ in range(2):
        asyncio.run(_handle_regular_payment(payload, db))

    assert _status(db, purchase.payment_id) == PaymentStatus.EXPIRED.value
    [entry] = _closure_entries(
        db, purchase.payment_id, AuditAction.PAYMENT_EXPIRED_BY_PROVIDER
    )
    _assert_scoped_system_entry(entry, db.get(Payments, purchase.payment_id))
    assert entry.details["previous_status"] == PaymentStatus.PENDING.value
    assert entry.details["event_type"] == "new_payment"
    assert entry.details["provider_status"] == "canceled"


@pytest.mark.parametrize("event_type", ["new_payment", "new_card_payment"])
def test_regular_payment_not_approved_returns_the_held_stock_once(
    db, purchase, event_type: str
) -> None:
    """A pending payment holds its units; the provider's refusal gives them back.

    Guards the handler going through ``update_status`` (which restores stock)
    rather than a plain field update, and doing so once across redelivery.
    """
    line = db.get(PaymentProducts, purchase.line_id)
    product = db.get(Products, line.product_id)
    product.total_stock_cap = 10
    product.total_stock_remaining = 9  # the pending line's held unit
    db.commit()
    body = _payment_body(event_type, purchase.external_id, status="canceled")
    payload = SimpleFIWebhookPayload(**body)

    for _ in range(2):
        asyncio.run(_handle_regular_payment(payload, db))

    db.expire_all()
    assert _status(db, purchase.payment_id) == PaymentStatus.EXPIRED.value
    assert db.get(Products, product.id).total_stock_remaining == 10


def test_plan_cancellation_records_audit_entry_once(
    client, db, plan_purchase, monkeypatch
) -> None:
    _bypass_cache(monkeypatch)
    plan = _plan(plan_purchase.plan_id, "cancelled", paid=0)
    plan_purchase.provider.plans[plan_purchase.plan_id] = plan
    body = _plan_body("installment_plan_cancelled", plan)

    for _ in range(3):
        assert client.post(WEBHOOK_PATH, json=body).status_code == 200

    assert _status(db, plan_purchase.payment_id) == PaymentStatus.CANCELLED.value
    [entry] = _closure_entries(
        db, plan_purchase.payment_id, AuditAction.PAYMENT_CANCELLED_BY_PROVIDER
    )
    _assert_scoped_system_entry(entry, db.get(Payments, plan_purchase.payment_id))
    assert entry.entity_label == plan_purchase.plan_id
    assert entry.details["previous_status"] == PaymentStatus.PENDING.value
    assert entry.details["event_type"] == "installment_plan_cancelled"
    assert entry.details["external_id"] == plan_purchase.plan_id
    assert entry.details["provider_status"] == "cancelled"
    assert "installments_paid" in entry.details
    assert "installments_total" in entry.details


def test_webhook_logs_render_their_values(db, purchase) -> None:
    """Loguru uses ``{}`` placeholders; ``%s`` would print the literal."""
    messages: list[str] = []
    sink_id = logger.add(lambda m: messages.append(str(m)), level="DEBUG")
    try:
        purchase.provider.payment_requests[purchase.external_id] = _payment_request(
            purchase.external_id, status="expired"
        )
        body = _payment_body("new_payment", purchase.external_id, status="expired")
        payload = SimpleFIWebhookPayload(**body)
        asyncio.run(_handle_regular_payment(payload, db))
    finally:
        logger.remove(sink_id)

    joined = "\n".join(messages)
    assert "%s" not in joined
    assert f"payment_request_id={purchase.external_id}" in joined
    assert (
        f"Payment {purchase.payment_id} marked as expired (status: expired)" in joined
    )
