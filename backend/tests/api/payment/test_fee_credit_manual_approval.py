"""Integration test: manual backoffice approval of APPLICATION_FEE payment.

RED-first (TDD): before the fix, PATCH /{payment_id} with status=approved on an
APPLICATION_FEE payment calls update_status which does NOT transition the application
out of PENDING_FEE and does NOT grant credit.  After the fix it must:

  1. Set payment.status = APPROVED.
  2. Transition application from PENDING_FEE → ACCEPTED (AUTO_ACCEPT popup, no strategy).
  3. Grant fee as credit: application.credit == fee_amount.
  4. Set fee_credit_granted = True.
  5. Write exactly one credit.granted audit log with source == "application_fee".
  6. NOT null existing settlement_currency on the payment (non-destructive overwrite).

The test is driven through the HTTP PATCH endpoint so the routing path in
update_payment() is covered, not just _handle_fee_payment_approved() directly.
"""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.audit_log.constants import AuditAction
from app.api.human.models import Humans
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus, PaymentType
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from tests.api.payment._credit_helpers import (
    credit_audit_entries,
    make_application,
    make_human,
    make_pending_payment,
    make_popup,
)

FEE_AMOUNT = Decimal("80.00")


def _make_fee_setup(
    db: Session, tenant: Tenants
) -> tuple[Popups, Humans, Applications, Payments]:
    popup = make_popup(
        db, tenant, requires_application_fee=True, application_fee_amount=FEE_AMOUNT
    )
    human = make_human(db, tenant)
    application = make_application(
        db, tenant, popup, human, status=ApplicationStatus.PENDING_FEE
    )
    payment = make_pending_payment(
        db,
        tenant,
        popup,
        application,
        amount=FEE_AMOUNT,
        payment_type=PaymentType.APPLICATION_FEE.value,
    )
    return popup, human, application, payment


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestManualFeeApprovalViaEndpoint:
    """PATCH /{payment_id} with status=approved on APPLICATION_FEE must route through
    _handle_fee_payment_approved so application transitions and credit is granted."""

    def test_manual_approval_transitions_application_and_grants_credit(
        self,
        db: Session,
        tenant_a: Tenants,
        client: TestClient,
        admin_token_tenant_a: str,
    ) -> None:
        """RED: before fix — application stays PENDING_FEE, no credit granted.
        GREEN: after fix — application transitions, credit == fee_amount, audit written."""
        _popup, human, application, payment = _make_fee_setup(db, tenant_a)

        # Approve via backoffice PATCH endpoint
        resp = client.patch(
            f"/api/v1/payments/{payment.id}",
            json={"status": "approved"},
            headers={
                "Authorization": f"Bearer {admin_token_tenant_a}",
                "X-Tenant-Id": str(tenant_a.id),
            },
        )
        assert resp.status_code == 200, resp.text

        # Payment must be APPROVED
        db.expire_all()
        db.refresh(payment)
        assert payment.status == PaymentStatus.APPROVED.value

        # Application must have transitioned out of PENDING_FEE
        db.refresh(application)
        assert application.status != ApplicationStatus.PENDING_FEE.value, (
            f"Application is still in PENDING_FEE after manual fee approval — "
            f"fix not applied: got {application.status!r}"
        )

        # Credit must be granted
        assert application.credit == FEE_AMOUNT, (
            f"Expected credit={FEE_AMOUNT}, got {application.credit} — "
            f"_handle_fee_payment_approved was not called from update_payment"
        )
        assert application.fee_credit_granted is True

        # Exactly one credit.granted audit log with source == "application_fee"
        entries = credit_audit_entries(db, human.id, AuditAction.CREDIT_GRANTED)
        assert len(entries) == 1, (
            f"Expected 1 credit.granted audit entry, got {len(entries)}"
        )
        assert entries[0].details["source"] == "application_fee"
        assert Decimal(str(entries[0].details["amount"])) == FEE_AMOUNT

    def test_settlement_currency_not_nulled_on_existing_value(
        self,
        db: Session,
        tenant_a: Tenants,
    ) -> None:
        """Non-destructive overwrite: passing settlement_currency=None must not null
        an existing value on the payment (covers the _handle_fee_payment_approved fix)."""
        import asyncio

        from app.api.payment.router import _handle_fee_payment_approved

        _popup, _human, _application, payment = _make_fee_setup(db, tenant_a)

        # Pre-set settlement_currency (simulates a partial update already recorded)
        payment.settlement_currency = "BTC"
        db.add(payment)
        db.flush()

        # Call handler with settlement_currency=None (manual path)
        asyncio.run(
            _handle_fee_payment_approved(
                db, payment, settlement_currency=None, source="manual"
            )
        )

        db.expire_all()
        db.refresh(payment)
        assert payment.settlement_currency == "BTC", (
            "settlement_currency was nulled out — the non-destructive guard is missing"
        )
