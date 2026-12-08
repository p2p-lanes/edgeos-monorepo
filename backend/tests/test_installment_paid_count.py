"""``installments_paid`` must equal the recorded installment rows, whatever
order SimpleFI delivers its webhooks in.

Regression for the double count where ``installment_plan_activated`` /
``installment_plan_completed`` synced ``paid_installments_count`` before the
installment's own webhook arrived, which then did ``+= 1`` on top (single
installment plans ended up 2/1) and skipped approval/confirmation because the
"first installment" check looked at the counter instead of the rows.

The fake session below keeps the committed installment rows, enforces the
``UNIQUE (payment_id, external_payment_id)`` constraint on flush and reloads
``payment.installments`` on ``refresh`` (the handlers' row lock), so every
scenario can assert counter == rows, one approval and one confirmation email.
"""

import asyncio
import importlib
import itertools
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from app.api.payment.models import PaymentInstallments
from app.api.payment.router import (
    _handle_installment_payment,
    _handle_installment_plan_activated,
    _handle_installment_plan_completed,
)
from app.api.payment.schemas import PaymentStatus, SimpleFIWebhookPayload

payment_router_module = importlib.import_module("app.api.payment.router")

PLAN_ID = "plan-paid-count"


class FakeWebhookCache:
    def __init__(self) -> None:
        self.fingerprints: set[str] = set()

    def add(self, fingerprint: str) -> bool:
        if fingerprint in self.fingerprints:
            return False
        self.fingerprints.add(fingerprint)
        return True


class StatefulDB:
    """Minimal session that tracks installment rows like the real table."""

    def __init__(self, payment: SimpleNamespace) -> None:
        self.payment = payment
        self.rows: list[PaymentInstallments] = []
        self.pending: list[PaymentInstallments] = []
        self.commits = 0
        self.rollbacks = 0
        self.locks = 0
        # When True, refresh() does not reveal rows committed by a
        # "concurrent" transaction (to exercise the unique-constraint path).
        self.stale_refresh = False

    def add(self, obj) -> None:
        if isinstance(obj, PaymentInstallments):
            self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            if any(
                r.payment_id == obj.payment_id
                and r.external_payment_id == obj.external_payment_id
                for r in self.rows
            ):
                self.pending = []
                raise IntegrityError("INSERT payment_installments", {}, Exception())
            self.rows.append(obj)
        self.pending = []
        if not self.stale_refresh:
            self.payment.installments = list(self.rows)

    def commit(self) -> None:
        self.flush()
        self.commits += 1

    def rollback(self) -> None:
        self.pending = []
        self.rollbacks += 1

    def refresh(self, obj, **kwargs) -> None:
        assert obj is self.payment
        assert kwargs.get("with_for_update") is True
        self.locks += 1
        if not self.stale_refresh:
            obj.installments = list(self.rows)


class Harness:
    def __init__(self, monkeypatch, *, on_approve=None) -> None:
        self.payment = SimpleNamespace(
            id="payment-paid-count",
            external_id=PLAN_ID,
            status=PaymentStatus.PENDING.value,
            tenant_id="tenant-x",
            installments=[],
            installments_paid=0,
            installments_total=None,
            is_installment_plan=True,
            amount_charged=None,
            source="SimpleFI",
        )
        self.db = StatefulDB(self.payment)
        self.cache = FakeWebhookCache()
        self.approvals = 0
        self.emails: list[object] = []
        harness = self

        class FakePaymentsCRUD:
            def get_by_external_id(self, _db, ext_id):
                assert ext_id == PLAN_ID
                return harness.payment

            def approve_payment(self, db, _payment_id, **_kwargs):
                harness.approvals += 1
                if on_approve is not None:
                    on_approve(harness.payment)
                harness.payment.status = PaymentStatus.APPROVED.value
                db.commit()
                return harness.payment

        async def fake_send_email(approved_payment, *, db_session):
            assert db_session is harness.db
            harness.emails.append(approved_payment)

        monkeypatch.setattr(payment_router_module, "payments_crud", FakePaymentsCRUD())
        monkeypatch.setattr(
            payment_router_module,
            "_send_payment_confirmed_email_best_effort",
            fake_send_email,
        )

    # --- events -------------------------------------------------------------

    def installment(self, pr_id: str, *, cache: FakeWebhookCache | None = None):
        payload = SimpleFIWebhookPayload.model_validate(
            {
                "id": f"evt-{pr_id}",
                "event_type": "new_payment",
                "entity_type": "payment_request",
                "entity_id": pr_id,
                "data": {
                    "payment_request": {
                        "id": pr_id,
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
                        "installment_plan_id": PLAN_ID,
                    },
                    "new_payment": {
                        "coin": "USD",
                        "hash": f"h-{pr_id}",
                        "amount": 100.0,
                        "paid_at": "2026-05-01T10:00:00Z",
                    },
                },
            }
        )
        return asyncio.run(
            _handle_installment_payment(payload, self.db, cache or self.cache)
        )

    def _plan_event(self, event_type: str, total: int, paid: int) -> dict:
        return {
            "id": f"evt-{event_type}",
            "event_type": event_type,
            "entity_type": "installment_plan",
            "entity_id": PLAN_ID,
            "data": {
                "installment_plan": {
                    "id": PLAN_ID,
                    "status": "completed"
                    if event_type == "installment_plan_completed"
                    else "active",
                    "paid_installments_count": paid,
                    "number_of_installments": total,
                    "user_email": "buyer@example.com",
                }
            },
        }

    def activated(self, total: int, paid: int):
        return asyncio.run(
            _handle_installment_plan_activated(
                self._plan_event("installment_plan_activated", total, paid),
                self.db,
                self.cache,
            )
        )

    def completed(self, total: int, paid: int):
        return asyncio.run(
            _handle_installment_plan_completed(
                self._plan_event("installment_plan_completed", total, paid),
                self.db,
                self.cache,
            )
        )

    # --- assertions ---------------------------------------------------------

    def assert_consistent(self, expected_rows: int) -> None:
        assert len(self.db.rows) == expected_rows
        assert len({r.external_payment_id for r in self.db.rows}) == expected_rows
        assert sorted(r.installment_number for r in self.db.rows) == list(
            range(1, expected_rows + 1)
        )
        assert self.payment.installments_paid == expected_rows
        assert self.payment.status == PaymentStatus.APPROVED.value
        assert self.approvals == 1
        assert self.emails == [self.payment]


def test_installment_then_activation(monkeypatch) -> None:
    h = Harness(monkeypatch)
    h.installment("pr-1")
    h.activated(total=1, paid=1)
    h.assert_consistent(1)


def test_activation_then_installment(monkeypatch) -> None:
    """Activation already reports the installment as paid before its webhook."""
    h = Harness(monkeypatch)
    h.activated(total=1, paid=1)
    assert h.payment.installments_paid == 1
    result = h.installment("pr-1")
    assert result == {"message": "Installment payment recorded"}
    h.assert_consistent(1)


def test_activation_without_paid_then_installment(monkeypatch) -> None:
    h = Harness(monkeypatch)
    h.activated(total=3, paid=0)
    h.installment("pr-1")
    assert h.payment.installments_paid == 1
    assert h.payment.installments_total == 3
    assert h.approvals == 1
    assert len(h.emails) == 1


def test_completion_then_installment(monkeypatch) -> None:
    """Completion approves (and confirms) a still-pending payment; the late
    installment webhook records the row without a second approval/email."""
    h = Harness(monkeypatch)
    h.completed(total=1, paid=1)
    assert h.approvals == 1
    h.installment("pr-1")
    h.assert_consistent(1)


def test_repeated_installment_is_counted_once(monkeypatch) -> None:
    h = Harness(monkeypatch)
    h.installment("pr-1")
    # Same delivery after a redis eviction: fresh cache, row already recorded.
    result = h.installment("pr-1", cache=FakeWebhookCache())
    assert result == {"message": "Installment payment already recorded"}
    h.activated(total=1, paid=1)
    h.assert_consistent(1)


def test_concurrent_duplicate_hits_unique_constraint(monkeypatch) -> None:
    """A concurrent delivery committed the row after our read: the unique
    constraint rejects the insert and the handler treats it as recorded."""
    h = Harness(monkeypatch)
    h.installment("pr-1")
    h.db.stale_refresh = True
    h.payment.installments = []  # this transaction did not see the row
    result = h.installment("pr-1", cache=FakeWebhookCache())
    assert result == {"message": "Installment payment already recorded"}
    assert h.db.rollbacks == 1
    h.db.stale_refresh = False
    h.payment.installments = list(h.db.rows)
    h.assert_consistent(1)


def test_approval_reread_does_not_increment_twice(monkeypatch) -> None:
    """approve_payment re-reads the row; if a concurrent activation already
    synced the count, applying the installment must not add on top of it."""

    def concurrent_activation_synced(payment) -> None:
        payment.installments_paid = 1

    h = Harness(monkeypatch, on_approve=concurrent_activation_synced)
    h.installment("pr-1")
    h.assert_consistent(1)


def test_multiple_installments_out_of_order(monkeypatch) -> None:
    """Multi-installment plan with plan events interleaved out of order."""
    h = Harness(monkeypatch)
    h.installment("pr-1")
    h.installment("pr-2")
    h.activated(total=3, paid=2)
    h.completed(total=3, paid=3)
    h.installment("pr-3")
    h.activated(total=3, paid=3)  # late redelivery with a fresh fingerprint
    h.assert_consistent(3)


def test_plan_events_never_lower_or_exceed_rows(monkeypatch) -> None:
    h = Harness(monkeypatch)
    h.installment("pr-1")
    h.installment("pr-2")
    # Stale plan snapshot reporting fewer paid installments: never lowers.
    h.activated(total=3, paid=0)
    assert h.payment.installments_paid == 2
    # Plan reporting more than we recorded: rows win while rows exist.
    h.completed(total=3, paid=3)
    assert h.payment.installments_paid == 2
    h.installment("pr-3")
    h.assert_consistent(3)


def _single_installment_events():
    return [
        ("installment", lambda h: h.installment("pr-1")),
        ("activated", lambda h: h.activated(total=1, paid=1)),
        ("completed", lambda h: h.completed(total=1, paid=1)),
    ]


@pytest.mark.parametrize(
    "order",
    list(itertools.permutations(_single_installment_events())),
    ids=lambda order: "->".join(name for name, _ in order),
)
def test_single_installment_plan_any_order(monkeypatch, order) -> None:
    """Pay-in-full plans must end 1/1 in every delivery order."""
    h = Harness(monkeypatch)
    for _name, event in order:
        event(h)
    h.assert_consistent(1)
    assert h.payment.installments_total == 1


def _three_installment_events():
    return [
        ("activated", lambda h: h.activated(total=3, paid=1)),
        ("pr-1", lambda h: h.installment("pr-1")),
        ("pr-2", lambda h: h.installment("pr-2")),
        ("pr-3", lambda h: h.installment("pr-3")),
        ("completed", lambda h: h.completed(total=3, paid=3)),
    ]


@pytest.mark.parametrize(
    "order",
    list(itertools.permutations(_three_installment_events())),
    ids=lambda order: "->".join(name for name, _ in order),
)
def test_three_installment_plan_any_order(monkeypatch, order) -> None:
    h = Harness(monkeypatch)
    for _name, event in order:
        event(h)
    h.assert_consistent(3)


# ----------------------------------------------------------------------------
# Real Postgres: unique constraint + row lock + relationship reload
# ----------------------------------------------------------------------------


def test_db_counter_matches_rows_and_constraint_rejects_duplicates(
    monkeypatch, db, tenant_a, popup_tenant_a
) -> None:
    import uuid
    from decimal import Decimal

    from sqlmodel import select

    from app.api.payment.models import Payments

    plan_id = f"plan-db-{uuid.uuid4().hex[:12]}"
    payment = Payments(
        tenant_id=tenant_a.id,
        popup_id=popup_tenant_a.id,
        status=PaymentStatus.APPROVED.value,
        amount=Decimal("100.00"),
        currency="USD",
        external_id=plan_id,
        is_installment_plan=True,
        installments_paid=0,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    async def no_email(*_args, **_kwargs):
        raise AssertionError("approved payment must not be re-confirmed")

    monkeypatch.setattr(
        payment_router_module, "_send_payment_confirmed_email_best_effort", no_email
    )

    def plan_event(event_type: str, total: int, paid: int) -> dict:
        return {
            "id": f"evt-{event_type}",
            "event_type": event_type,
            "entity_type": "installment_plan",
            "entity_id": plan_id,
            "data": {
                "installment_plan": {
                    "id": plan_id,
                    "status": "active",
                    "paid_installments_count": paid,
                    "number_of_installments": total,
                    "user_email": "buyer@example.com",
                }
            },
        }

    def installment_payload(pr_id: str) -> SimpleFIWebhookPayload:
        return SimpleFIWebhookPayload.model_validate(
            {
                "id": f"evt-{pr_id}",
                "event_type": "new_payment",
                "entity_type": "payment_request",
                "entity_id": pr_id,
                "data": {
                    "payment_request": {
                        "id": pr_id,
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
                        "hash": f"h-{pr_id}",
                        "amount": 100.0,
                        "paid_at": "2026-05-01T10:00:00Z",
                    },
                },
            }
        )

    try:
        # Activation first (reports the installment as paid), then the
        # installment itself, then a redelivery after cache eviction.
        asyncio.run(
            _handle_installment_plan_activated(
                plan_event("installment_plan_activated", 1, 1), db, FakeWebhookCache()
            )
        )
        asyncio.run(
            _handle_installment_payment(
                installment_payload("pr-db-1"), db, FakeWebhookCache()
            )
        )
        result = asyncio.run(
            _handle_installment_payment(
                installment_payload("pr-db-1"), db, FakeWebhookCache()
            )
        )
        assert result == {"message": "Installment payment already recorded"}
        db.rollback()  # release the row lock taken by the no-op redelivery

        db.refresh(payment)
        rows = db.exec(
            select(PaymentInstallments).where(
                PaymentInstallments.payment_id == payment.id
            )
        ).all()
        assert len(rows) == 1
        assert payment.installments_paid == 1
        assert payment.installments_total == 1

        # The constraint itself rejects a second row for the same request.
        db.add(
            PaymentInstallments(
                tenant_id=payment.tenant_id,
                payment_id=payment.id,
                external_payment_id="pr-db-1",
                installment_number=2,
                amount=Decimal("100.00"),
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
    finally:
        for row in db.exec(
            select(PaymentInstallments).where(
                PaymentInstallments.payment_id == payment.id
            )
        ).all():
            db.delete(row)
        db.delete(payment)
        db.commit()
