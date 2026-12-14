"""Application credit: the adjust helper, debit at payment creation, and
restore when a pending payment ends without being approved."""

import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from sqlmodel import Session

from app.api.application.models import Applications
from app.api.attendee.crud import generate_check_in_code
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.audit_log.actor import actor_from_human, actor_from_system
from app.api.audit_log.constants import AuditAction
from app.api.payment.crud import adjust_application_credit, payments_crud
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentCreate, PaymentProductRequest, PaymentStatus
from app.api.product.models import Products
from app.api.tenant.models import Tenants
from tests.api.payment._credit_helpers import (
    credit_audit_entries,
    fresh_credit,
    make_application,
    make_attendee,
    make_human,
    make_pending_payment,
    make_popup,
    make_product,
)


def _create_payment(
    db: Session,
    application: Applications,
    attendee: Attendees,
    products: list[Products],
    *,
    mock_simplefi: bool = False,
    **kwargs,
):
    obj = PaymentCreate(
        application_id=application.id,
        products=[
            PaymentProductRequest(
                product_id=product.id, attendee_id=attendee.id, quantity=1
            )
            for product in products
        ],
        edit_passes=kwargs.pop("edit_passes", False),
    )
    if not mock_simplefi:
        return payments_crud.create_payment(db, obj, attribution=None, **kwargs)

    resp = MagicMock()
    resp.id = f"sf-{uuid.uuid4().hex[:8]}"
    resp.status = "pending"
    resp.checkout_url = "https://simplefi.co/checkout/test"
    resp.is_installment_plan = False
    with patch("app.services.simplefi.get_simplefi_client") as factory:
        factory.return_value.create_payment.return_value = resp
        return payments_crud.create_payment(db, obj, attribution=None, **kwargs)


class TestAdjustApplicationCredit:
    def test_grant_increases_credit_and_writes_audit_log(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)

        new_balance = adjust_application_credit(
            db,
            application,
            Decimal("50"),
            kind=AuditAction.CREDIT_GRANTED,
            source="manual",
            actor=actor_from_system(),
        )
        db.commit()

        assert new_balance == Decimal("50")
        assert fresh_credit(db, application.id) == Decimal("50")
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_GRANTED)
        assert len(entries) == 1
        assert Decimal(entries[0].details["amount"]) == Decimal("50")
        assert entries[0].details["source"] == "manual"

    def test_debit_decreases_credit_and_writes_audit_log(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(
            db, tenant_a, popup, human, credit=Decimal("100")
        )

        new_balance = adjust_application_credit(
            db,
            application,
            Decimal("-40"),
            kind=AuditAction.CREDIT_APPLIED,
            source="purchase",
            actor=actor_from_system(),
        )
        db.commit()

        assert new_balance == Decimal("60")
        assert fresh_credit(db, application.id) == Decimal("60")
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED)
        assert len(entries) == 1
        assert Decimal(entries[0].details["amount"]) == Decimal("-40")

    def test_restore_links_the_payment_in_the_audit_log(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        payment = make_pending_payment(db, tenant_a, popup, application)

        new_balance = adjust_application_credit(
            db,
            application,
            Decimal("30"),
            kind=AuditAction.CREDIT_RESTORED,
            source="purchase",
            actor=actor_from_system(),
            payment=payment,
        )
        db.commit()

        assert new_balance == Decimal("30")
        assert fresh_credit(db, application.id) == Decimal("30")
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_RESTORED)
        assert len(entries) == 1
        assert entries[0].details["payment_id"] == str(payment.id)

    def test_over_debit_raises_value_error(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human, credit=Decimal("20"))

        with pytest.raises(ValueError, match="balance"):
            adjust_application_credit(
                db,
                application,
                Decimal("-50"),
                kind=AuditAction.CREDIT_APPLIED,
                source="purchase",
                actor=actor_from_system(),
            )
        db.rollback()

    def test_zero_delta_is_a_noop_without_audit_entry(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)

        new_balance = adjust_application_credit(
            db,
            application,
            Decimal("0"),
            kind=AuditAction.CREDIT_APPLIED,
            source="purchase",
            actor=actor_from_system(),
        )
        db.commit()

        assert new_balance == Decimal("0")
        assert credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED) == []


class TestCreditDebitAtPaymentCreation:
    def test_positive_amount_debits_full_balance_even_without_edit_passes(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """credit=50, cart=100 -> SimpleFI charge for the rest, credit_applied=50."""
        popup = make_popup(
            db, tenant_a, edit_passes_enabled=False, simplefi_api_key="fake-key"
        )
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human, credit=Decimal("50"))
        attendee = make_attendee(db, tenant_a, popup, application)
        product = make_product(db, tenant_a, popup, price=Decimal("100"))

        payment, _ = _create_payment(
            db, application, attendee, [product], mock_simplefi=True
        )

        db.expire_all()
        assert db.get(Payments, payment.id).credit_applied == Decimal("50")
        assert fresh_credit(db, application.id) == Decimal("0")
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED)
        assert len(entries) == 1
        assert Decimal(entries[0].details["amount"]) == Decimal("-50")

    def test_zero_credit_no_debit_no_audit_entry(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a, simplefi_api_key="fake-key")
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        attendee = make_attendee(db, tenant_a, popup, application)
        product = make_product(db, tenant_a, popup, price=Decimal("80"))

        payment, _ = _create_payment(
            db, application, attendee, [product], mock_simplefi=True
        )

        db.expire_all()
        assert db.get(Payments, payment.id).credit_applied == Decimal("0")
        assert fresh_credit(db, application.id) == Decimal("0")
        assert credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED) == []

    def test_credit_applied_full_balance_with_non_discountable_product(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """credit=50, discountable $30 + non-discountable $100 -> charge 80.

        credit_applied is the full stored balance (50), not capped at the
        discountable subtotal (30).
        """
        popup = make_popup(
            db, tenant_a, edit_passes_enabled=False, simplefi_api_key="fake-key"
        )
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human, credit=Decimal("50"))
        attendee = make_attendee(db, tenant_a, popup, application)
        disc = make_product(db, tenant_a, popup, price=Decimal("30"))
        nondisc = make_product(
            db, tenant_a, popup, price=Decimal("100"), discountable=False
        )

        payment, preview = _create_payment(
            db, application, attendee, [disc, nondisc], mock_simplefi=True
        )

        db.expire_all()
        assert preview.amount == Decimal("80.00")
        assert db.get(Payments, payment.id).credit_applied == Decimal("50")
        assert fresh_credit(db, application.id) == Decimal("0")
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED)
        assert len(entries) == 1
        assert Decimal(entries[0].details["amount"]) == Decimal("-50")

    def test_full_credit_cover_approves_zero_amount_payment(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(
            db, tenant_a, popup, human, credit=Decimal("100")
        )
        attendee = make_attendee(db, tenant_a, popup, application)
        product = make_product(db, tenant_a, popup, price=Decimal("100"))

        payment, _ = _create_payment(db, application, attendee, [product])

        db.expire_all()
        payment = db.get(Payments, payment.id)
        assert payment.status == PaymentStatus.APPROVED.value
        assert payment.credit_applied == Decimal("100")
        assert fresh_credit(db, application.id) == Decimal("0")
        assert len(credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED)) == 1

    def test_leftover_credit_is_kept_when_credit_exceeds_cart(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """credit=200, cart=60 -> approved, credit_applied=60, balance 140."""
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(
            db, tenant_a, popup, human, credit=Decimal("200")
        )
        attendee = make_attendee(db, tenant_a, popup, application)
        product = make_product(db, tenant_a, popup, price=Decimal("60"))

        payment, _ = _create_payment(db, application, attendee, [product])

        db.expire_all()
        payment = db.get(Payments, payment.id)
        assert payment.status == PaymentStatus.APPROVED.value
        assert payment.credit_applied == Decimal("60")
        assert fresh_credit(db, application.id) == Decimal("140")

    def test_edit_passes_give_up_surplus_is_granted_with_edit_passes_source(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Owned $100 pass, new $30 cart with edit_passes -> $70 surplus stored."""
        popup = make_popup(db, tenant_a, edit_passes_enabled=True)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        attendee = make_attendee(db, tenant_a, popup, application)
        old_product = make_product(db, tenant_a, popup, price=Decimal("100"))
        db.add(
            AttendeeProducts(
                tenant_id=tenant_a.id,
                attendee_id=attendee.id,
                product_id=old_product.id,
                quantity=1,
                check_in_code=generate_check_in_code(),
            )
        )
        db.flush()
        new_product = make_product(db, tenant_a, popup, price=Decimal("30"))

        payment, _ = _create_payment(
            db, application, attendee, [new_product], edit_passes=True
        )

        db.expire_all()
        assert db.get(Payments, payment.id).status == PaymentStatus.APPROVED.value
        assert fresh_credit(db, application.id) == Decimal("70")
        granted = credit_audit_entries(db, human.id, AuditAction.CREDIT_GRANTED)
        assert len(granted) == 1
        assert granted[0].details["source"] == "edit_passes"

    def test_non_edit_surplus_uses_purchase_source_and_human_actor(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """A plain purchase settled from stored credit is audited as a purchase
        by the buying human, not a system edit_passes give-up."""
        popup = make_popup(db, tenant_a, edit_passes_enabled=False)
        human = make_human(db, tenant_a)
        application = make_application(
            db, tenant_a, popup, human, credit=Decimal("100")
        )
        attendee = make_attendee(db, tenant_a, popup, application)
        product = make_product(db, tenant_a, popup, price=Decimal("30"))

        payment, _ = _create_payment(
            db, application, attendee, [product], actor=actor_from_human(human)
        )

        db.expire_all()
        assert db.get(Payments, payment.id).status == PaymentStatus.APPROVED.value
        assert fresh_credit(db, application.id) == Decimal("70")
        applied = credit_audit_entries(db, human.id, AuditAction.CREDIT_APPLIED)
        assert len(applied) == 1
        assert applied[0].details["source"] == "purchase"
        assert applied[0].actor_type == "human"


class TestCreditRestoreOnTerminalStatus:
    @pytest.mark.parametrize(
        ("terminal_status", "credit_applied"),
        [
            (PaymentStatus.EXPIRED, Decimal("50")),
            (PaymentStatus.CANCELLED, Decimal("30")),
        ],
    )
    def test_terminal_status_restores_credit(
        self,
        db: Session,
        tenant_a: Tenants,
        terminal_status: PaymentStatus,
        credit_applied: Decimal,
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        payment = make_pending_payment(
            db, tenant_a, popup, application, credit_applied=credit_applied
        )

        payments_crud.update_status(db, payment.id, terminal_status)

        assert fresh_credit(db, application.id) == credit_applied
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_RESTORED)
        assert len(entries) == 1
        assert Decimal(entries[0].details["amount"]) == credit_applied

    def test_double_expire_is_idempotent(self, db: Session, tenant_a: Tenants) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        payment = make_pending_payment(
            db, tenant_a, popup, application, credit_applied=Decimal("50")
        )

        payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)
        assert fresh_credit(db, application.id) == Decimal("50")
        payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)
        assert fresh_credit(db, application.id) == Decimal("50")

        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_RESTORED)
        assert len(entries) == 1

    def test_zero_credit_applied_not_restored(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = make_popup(db, tenant_a)
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        payment = make_pending_payment(db, tenant_a, popup, application)

        payments_crud.update_status(db, payment.id, PaymentStatus.EXPIRED)

        assert fresh_credit(db, application.id) == Decimal("0")
        assert credit_audit_entries(db, human.id, AuditAction.CREDIT_RESTORED) == []
