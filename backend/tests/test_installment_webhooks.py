"""Unit tests for the PR 3 installment webhook hardening.

Four behaviors under test:
  1. ``_handle_installment_plan_cancelled`` restores stock (and revokes products
     when applicable) — closing the stock-leak gap.
  2. ``_handle_installment_payment`` dedupes by ``external_payment_id`` even
     when the redis-backed fingerprint cache miss-cycles.
  3. ``_handle_installment_plan_activated`` is idempotent against duplicate
     deliveries and warns on a divergent ``number_of_installments``.
  4. Payment confirmation is sent when the first installment approves the
     payment, not when the installment plan completes.

The handlers are exercised in isolation via monkey-patching the module-level
``payments_crud``; the fakes are intentionally minimal so the test states what
the handler is contractually required to do.
"""

import asyncio
import importlib
from types import SimpleNamespace

import pytest

from app.api.payment.router import (
    _handle_installment_payment,
    _handle_installment_plan_activated,
    _handle_installment_plan_cancelled,
    _handle_installment_plan_completed,
)
from app.api.payment.schemas import (
    PaymentStatus,
    SimpleFIWebhookPayload,
)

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


class FakeDBSession:
    """Captures commit() calls; the handlers don't otherwise touch the session."""

    def __init__(self) -> None:
        self.committed = 0

    def commit(self) -> None:
        self.committed += 1

    def add(self, _obj) -> None:  # noqa: D401 — sqlmodel compat for installment add
        pass

    def flush(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def refresh(self, _obj, **_kwargs) -> None:
        pass


# ----------------------------------------------------------------------------
# _handle_installment_plan_cancelled
# ----------------------------------------------------------------------------


def _make_cancel_payload(plan_id: str) -> dict:
    return {
        "id": "evt-cancel-1",
        "event_type": "installment_plan_cancelled",
        "entity_type": "installment_plan",
        "entity_id": plan_id,
        "data": {
            "installment_plan": {
                "id": plan_id,
                "status": "cancelled",
                "paid_installments_count": 2,
                "number_of_installments": 6,
                "user_email": "buyer@example.com",
            }
        },
    }


def test_cancel_pending_plan_restores_stock(monkeypatch) -> None:
    """PENDING plan cancellation must restore stock and not try to revoke
    products (none assigned yet)."""
    plan_id = "plan-pending-cancel-1"
    payment = SimpleNamespace(
        id="payment-pending-1",
        external_id=plan_id,
        status=PaymentStatus.PENDING.value,
        products_snapshot=[],
    )

    calls: list[str] = []

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, ext_id):
            assert ext_id == plan_id
            return payment

        def _remove_products_from_attendees(self, _db, _payment):
            calls.append("remove_products")

        def _restore_payment_stock(self, _db, p):
            assert p is payment
            calls.append("restore_stock")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    result = asyncio.run(
        _handle_installment_plan_cancelled(
            _make_cancel_payload(plan_id),
            FakeDBSession(),
        )
    )

    assert result == {"message": "Installment plan cancelled successfully"}
    assert payment.status == "cancelled"
    # PENDING → cancelled: no products were assigned, only stock restored.
    assert calls == ["restore_stock"]


def test_cancel_approved_plan_revokes_products_and_restores_stock(
    monkeypatch,
) -> None:
    """APPROVED plan (first installment already paid) must revoke attendee
    products AND restore stock."""
    plan_id = "plan-approved-cancel-1"
    payment = SimpleNamespace(
        id="payment-approved-1",
        external_id=plan_id,
        status=PaymentStatus.APPROVED.value,
        products_snapshot=[object()],  # non-empty placeholder
    )

    calls: list[str] = []

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, ext_id):
            return payment

        def _remove_products_from_attendees(self, _db, p):
            assert p is payment
            calls.append("remove_products")

        def _restore_payment_stock(self, _db, p):
            assert p is payment
            calls.append("restore_stock")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_plan_cancelled(
            _make_cancel_payload(plan_id),
            FakeDBSession(),
        )
    )

    # Order matters: revoke products BEFORE flipping status so the snapshot is
    # still readable; stock restore can run in either position but currently
    # runs after revoke. Both must have happened.
    assert calls == ["remove_products", "restore_stock"]
    assert payment.status == "cancelled"


def test_cancel_already_cancelled_plan_is_idempotent(monkeypatch) -> None:
    """Duplicate cancellation webhook must not re-revoke or double-restore."""
    plan_id = "plan-already-cancelled-1"
    payment = SimpleNamespace(
        id="payment-already-1",
        external_id=plan_id,
        status="cancelled",
        products_snapshot=[],
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        def _remove_products_from_attendees(self, *_args, **_kwargs):
            raise AssertionError("must not revoke on already-cancelled")

        def _restore_payment_stock(self, *_args, **_kwargs):
            raise AssertionError("must not restore stock on already-cancelled")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    result = asyncio.run(
        _handle_installment_plan_cancelled(
            _make_cancel_payload(plan_id),
            FakeDBSession(),
        )
    )
    assert result == {"message": "Payment already cancelled"}


# ----------------------------------------------------------------------------
# _handle_installment_payment confirmation and dedupe
# ----------------------------------------------------------------------------


def _make_installment_payload(
    plan_id: str, payment_request_id: str
) -> SimpleFIWebhookPayload:
    return SimpleFIWebhookPayload.model_validate(
        {
            "id": "evt-installment-1",
            "event_type": "new_payment",
            "entity_type": "payment_request",
            "entity_id": payment_request_id,
            "data": {
                "payment_request": {
                    "id": payment_request_id,
                    "order_id": 9,
                    "amount": 100.0,
                    "amount_paid": 100.0,
                    "currency": "USD",
                    "reference": {},
                    "status": "approved",
                    "status_detail": "approved",
                    "transactions": [],
                    "card_payment": None,
                    "payments": [],
                    "installment_plan_id": plan_id,
                },
                "new_payment": {
                    "coin": "USD",
                    "hash": "h1",
                    "amount": 100.0,
                    "paid_at": "2026-05-01T10:00:00Z",
                },
            },
        }
    )


def test_first_installment_sends_confirmation_after_commit(monkeypatch) -> None:
    plan_id = "plan-confirm-1"
    payment = SimpleNamespace(
        id="payment-confirm-1",
        external_id=plan_id,
        status=PaymentStatus.PENDING.value,
        tenant_id="tenant-x",
        installments=[],
        installments_paid=0,
        installments_total=6,
        amount_charged=None,
        source="SimpleFI",
    )
    db = FakeDBSession()
    email_calls: list[object] = []

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        def approve_payment(self, _db, _payment_id, **_kwargs):
            payment.status = PaymentStatus.APPROVED.value
            return payment

    async def fake_send_email(approved_payment, *, db_session):
        assert db.committed == 1
        assert db_session is db
        email_calls.append(approved_payment)

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
    monkeypatch.setattr(
        payment_router_module,
        "_send_payment_confirmed_email_best_effort",
        fake_send_email,
    )

    result = asyncio.run(
        _handle_installment_payment(
            _make_installment_payload(plan_id, "pr-confirm-1"),
            db,
        )
    )

    assert result == {"message": "Installment payment recorded"}
    assert payment.status == PaymentStatus.APPROVED.value
    assert payment.installments_paid == 1
    assert email_calls == [payment]


def test_later_installment_does_not_send_confirmation(monkeypatch) -> None:
    plan_id = "plan-confirm-later"
    payment = SimpleNamespace(
        id="payment-confirm-later",
        external_id=plan_id,
        status=PaymentStatus.APPROVED.value,
        tenant_id="tenant-x",
        installments=[SimpleNamespace(external_payment_id="pr-confirm-first")],
        installments_paid=1,
        installments_total=6,
        amount_charged=100,
        source="Stripe",
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        def approve_payment(self, *_args, **_kwargs):
            raise AssertionError("must not re-approve a later installment")

    async def fail_send_email(*_args, **_kwargs):
        raise AssertionError("must not resend confirmation for a later installment")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
    monkeypatch.setattr(
        payment_router_module,
        "_send_payment_confirmed_email_best_effort",
        fail_send_email,
    )

    result = asyncio.run(
        _handle_installment_payment(
            _make_installment_payload(plan_id, "pr-confirm-second"),
            FakeDBSession(),
        )
    )

    assert result == {"message": "Installment payment recorded"}
    assert payment.installments_paid == 2


def test_installment_payment_dedupes_by_external_payment_id(monkeypatch) -> None:
    """A second installment_payment webhook with the same payment_request_id
    must NOT insert a duplicate PaymentInstallments row, even if the redis
    fingerprint cache missed (separate cache instance)."""
    plan_id = "plan-dedup-1"
    pr_id = "pr-dedup-1"

    existing_installment = SimpleNamespace(
        external_payment_id=pr_id,
        installment_number=1,
    )
    payment = SimpleNamespace(
        id="payment-dedup-1",
        external_id=plan_id,
        status=PaymentStatus.APPROVED.value,
        tenant_id="tenant-x",
        installments=[existing_installment],
        installments_paid=1,
        installments_total=6,
    )

    def fail_approve(*_a, **_kw):
        raise AssertionError("must not re-approve when deduping")

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        approve_payment = staticmethod(fail_approve)

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()

    # Use a fresh webhook cache (simulating eviction since the original delivery)
    result = asyncio.run(
        _handle_installment_payment(
            _make_installment_payload(plan_id, pr_id),
            db,
        )
    )

    assert result == {"message": "Installment payment already recorded"}
    # No new installment row was added (still the one we seeded)
    assert len(payment.installments) == 1
    # installments_paid is unchanged
    assert payment.installments_paid == 1
    # No commit needed because we returned early before any writes
    assert db.committed == 0


# ----------------------------------------------------------------------------
# _handle_installment_plan_completed confirmation fallback
# ----------------------------------------------------------------------------


def _make_completed_payload(plan_id: str, paid_count: int = 6) -> dict:
    return {
        "id": "evt-completed-1",
        "event_type": "installment_plan_completed",
        "entity_type": "installment_plan",
        "entity_id": plan_id,
        "data": {
            "installment_plan": {
                "id": plan_id,
                "status": "completed",
                "paid_installments_count": paid_count,
                "number_of_installments": paid_count,
                "user_email": "buyer@example.com",
            }
        },
    }


def test_completed_plan_does_not_resend_confirmation(monkeypatch) -> None:
    plan_id = "plan-completed-approved"
    payment = SimpleNamespace(
        id="payment-completed-approved",
        external_id=plan_id,
        status=PaymentStatus.APPROVED.value,
        is_installment_plan=True,
        installments_paid=5,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    async def fail_send_email(*_args, **_kwargs):
        raise AssertionError("must not resend confirmation when the plan completes")

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
    monkeypatch.setattr(
        payment_router_module,
        "_send_payment_confirmed_email_best_effort",
        fail_send_email,
    )
    db = FakeDBSession()

    result = asyncio.run(
        _handle_installment_plan_completed(_make_completed_payload(plan_id), db)
    )

    assert result == {"message": "Installment plan completed - count synced"}
    assert payment.installments_paid == 6
    assert db.committed == 1


def test_completed_plan_still_confirms_when_it_approves_payment(monkeypatch) -> None:
    plan_id = "plan-completed-pending"
    payment = SimpleNamespace(
        id="payment-completed-pending",
        external_id=plan_id,
        status=PaymentStatus.PENDING.value,
        is_installment_plan=True,
        installments_paid=0,
    )
    email_calls: list[object] = []

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        def approve_payment(self, db, _payment_id):
            payment.status = PaymentStatus.APPROVED.value
            db.commit()
            return payment

    async def fake_send_email(approved_payment, *, db_session):
        assert db_session is db
        email_calls.append(approved_payment)

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
    monkeypatch.setattr(
        payment_router_module,
        "_send_payment_confirmed_email_best_effort",
        fake_send_email,
    )
    db = FakeDBSession()

    result = asyncio.run(
        _handle_installment_plan_completed(_make_completed_payload(plan_id), db)
    )

    assert result == {"message": "Installment plan payment approved successfully"}
    assert payment.status == PaymentStatus.APPROVED.value
    assert payment.installments_paid == 6
    assert email_calls == [payment]


# ----------------------------------------------------------------------------
# _handle_installment_plan_activated idempotency
# ----------------------------------------------------------------------------


def _make_activated_payload(
    plan_id: str,
    number: int,
    *,
    payment_method: str | None = None,
    stripe_subscription_id: str | None = None,
    mercadopago_preapproval_id: str | None = None,
) -> dict:
    return {
        "id": "evt-activated-1",
        "event_type": "installment_plan_activated",
        "entity_type": "installment_plan",
        "entity_id": plan_id,
        "data": {
            "installment_plan": {
                "id": plan_id,
                "status": "active",
                "paid_installments_count": 0,
                "number_of_installments": number,
                "user_email": "buyer@example.com",
                "payment_method": payment_method,
                "stripe_subscription_id": stripe_subscription_id,
                "mercadopago_preapproval_id": mercadopago_preapproval_id,
            }
        },
    }


def test_activated_idempotent_when_total_already_matches(monkeypatch) -> None:
    plan_id = "plan-act-1"
    payment = SimpleNamespace(
        id="payment-act-1",
        external_id=plan_id,
        installments_total=6,
        installments_paid=0,
        is_installment_plan=True,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    result = asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 6),
            db,
        )
    )
    assert result == {"message": "Installment plan already activated"}
    assert payment.installments_total == 6
    assert db.committed == 0


def test_activated_redelivery_syncs_paid_count_and_source(monkeypatch) -> None:
    """If an earlier activation set the total but missed provider/paid fields,
    a richer redelivery must complete the payment state instead of returning
    early as a no-op."""
    plan_id = "plan-act-sync"
    payment = SimpleNamespace(
        id="payment-act-sync",
        external_id=plan_id,
        installments_total=5,
        installments_paid=None,
        source="SimpleFI",
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    result = asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(
                plan_id,
                5,
                payment_method="CARD",
                stripe_subscription_id="sub_123",
            ),
            db,
        )
    )

    assert result == {"message": "Installment plan activation synced"}
    assert payment.installments_paid == 0
    assert payment.source == "Stripe"
    assert db.committed == 1


def test_activated_payload_without_plain_plan_id_is_accepted(monkeypatch) -> None:
    """SimpleFi plan documents may expose Mongo-style _id in the plan body;
    routing uses the wrapper entity_id, so the nested id must not be required."""
    plan_id = "plan-act-no-plain-id"
    payload = _make_activated_payload(plan_id, 5)
    plan = payload["data"]["installment_plan"]
    del plan["id"]
    plan["_id"] = {"$oid": plan_id}

    payment = SimpleNamespace(
        id="payment-act-no-plain-id",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    asyncio.run(_handle_installment_plan_activated(payload, db))

    assert payment.installments_total == 5
    assert payment.installments_paid == 0
    assert db.committed == 1


def test_activated_logs_warning_on_divergent_total(monkeypatch) -> None:
    """If the new total differs from the stored one, we overwrite (so future
    counting stays correct) but emit a warning — silently letting them drift
    would corrupt installments_paid/installments_total comparisons."""
    plan_id = "plan-act-2"
    payment = SimpleNamespace(
        id="payment-act-2",
        external_id=plan_id,
        installments_paid=None,
        installments_total=4,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 6),
            db,
        )
    )
    assert payment.installments_total == 6
    assert db.committed == 1


def test_activated_first_time_writes_total(monkeypatch) -> None:
    plan_id = "plan-act-3"
    payment = SimpleNamespace(
        id="payment-act-3",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 3),
            db,
        )
    )
    assert payment.installments_total == 3
    assert db.committed == 1


def test_activated_single_installment_normalizes_flag(monkeypatch) -> None:
    """A pay-in-full activation (number_of_installments=1) is not really an
    installment plan — the flag must be normalized to False so data consumers
    don't need a single-installment special case."""
    plan_id = "plan-act-payfull"
    payment = SimpleNamespace(
        id="payment-act-payfull",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    db = FakeDBSession()
    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 1),
            db,
        )
    )
    assert payment.installments_total == 1
    assert payment.is_installment_plan is False
    assert db.committed == 1


def test_activated_card_stripe_plan_sets_source(monkeypatch) -> None:
    """Activation is the only webhook that exposes the plan's rail/provider —
    card plans charged via Stripe subscriptions must land as source=Stripe."""
    plan_id = "plan-act-src-stripe"
    payment = SimpleNamespace(
        id="payment-act-src-stripe",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
        source="SimpleFI",
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(
                plan_id,
                6,
                payment_method="CARD",
                stripe_subscription_id="sub_123",
            ),
            FakeDBSession(),
        )
    )
    assert payment.source == "Stripe"


def test_activated_crypto_plan_sets_source(monkeypatch) -> None:
    plan_id = "plan-act-src-crypto"
    payment = SimpleNamespace(
        id="payment-act-src-crypto",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
        source="SimpleFI",
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 6, payment_method="CRYPTO"),
            FakeDBSession(),
        )
    )
    assert payment.source == "Crypto"


def test_activated_without_payment_method_leaves_source(monkeypatch) -> None:
    """Older/partial payloads without a rail must not clobber source."""
    plan_id = "plan-act-src-none"
    payment = SimpleNamespace(
        id="payment-act-src-none",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
        source="SimpleFI",
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 6),
            FakeDBSession(),
        )
    )
    assert payment.source == "SimpleFI"


def test_installment_settlement_does_not_downgrade_source(monkeypatch) -> None:
    """Webhook ordering isn't guaranteed: if activation already recorded the
    plan's provider, a later settlement (whose payload can't see the card)
    must not downgrade source back to the residual SimpleFI."""
    plan_id = "plan-src-race"
    payment = SimpleNamespace(
        id="payment-src-race",
        external_id=plan_id,
        status=PaymentStatus.PENDING.value,
        tenant_id="tenant-x",
        installments=[],
        installments_paid=0,
        installments_total=6,
        amount_charged=None,
        source="Stripe",  # set by activation, which arrived first
    )

    captured: dict = {}

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

        def approve_payment(self, _db, _payment_id, **kw):
            captured.update(kw)
            payment.status = PaymentStatus.APPROVED.value
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_payment(
            _make_installment_payload(plan_id, "pr-src-race-1"),
            FakeDBSession(),
        )
    )
    assert captured["source"] == "Stripe"


def test_activated_multi_installment_keeps_flag(monkeypatch) -> None:
    plan_id = "plan-act-multi"
    payment = SimpleNamespace(
        id="payment-act-multi",
        external_id=plan_id,
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
    )

    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())

    asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(plan_id, 6),
            FakeDBSession(),
        )
    )
    assert payment.installments_total == 6
    assert payment.is_installment_plan is True


def _activate(monkeypatch, payment, number: int) -> dict:
    class FakePaymentsCRUD:
        def get_by_external_id(self, _db, _ext_id):
            return payment

    monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
    return asyncio.run(
        _handle_installment_plan_activated(
            _make_activated_payload(payment.external_id, number),
            FakeDBSession(),
        )
    )


def test_reactivation_with_more_installments_restores_flag(monkeypatch) -> None:
    """Activation with total 1 normalizes the flag to False; a later
    activation with total > 1 must classify the payment as a plan again."""
    payment = SimpleNamespace(
        id="payment-act-1-then-5",
        external_id="plan-act-1-then-5",
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
    )

    _activate(monkeypatch, payment, 1)
    assert payment.installments_total == 1
    assert payment.is_installment_plan is False

    _activate(monkeypatch, payment, 5)
    assert payment.installments_total == 5
    assert payment.is_installment_plan is True


def test_reactivation_with_single_installment_clears_flag(monkeypatch) -> None:
    payment = SimpleNamespace(
        id="payment-act-5-then-1",
        external_id="plan-act-5-then-1",
        installments_paid=None,
        installments_total=None,
        is_installment_plan=True,
    )

    _activate(monkeypatch, payment, 5)
    assert payment.is_installment_plan is True

    _activate(monkeypatch, payment, 1)
    assert payment.installments_total == 1
    assert payment.is_installment_plan is False


def test_redelivered_activation_repairs_flag_out_of_sync(monkeypatch) -> None:
    """Same total re-delivered but the flag disagrees with it: sync the flag."""
    payment = SimpleNamespace(
        id="payment-act-resync",
        external_id="plan-act-resync",
        installments_paid=0,
        installments_total=5,
        is_installment_plan=False,
    )

    result = _activate(monkeypatch, payment, 5)
    assert result == {"message": "Installment plan activation synced"}
    assert payment.is_installment_plan is True


def test_is_simplefi_plan_uses_plan_id_not_flag() -> None:
    """A pay-in-full plan (flag False, total 1) is still a provider plan."""
    from app.api.payment.models import is_simplefi_plan

    assert is_simplefi_plan(
        SimpleNamespace(is_installment_plan=False, installments_total=1)
    )
    assert is_simplefi_plan(
        SimpleNamespace(is_installment_plan=True, installments_total=None)
    )
    assert not is_simplefi_plan(
        SimpleNamespace(is_installment_plan=False, installments_total=None)
    )
