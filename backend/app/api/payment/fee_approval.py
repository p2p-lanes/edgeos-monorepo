"""Approval of application-fee payments, shared by every approval path.

A fee payment can be approved by the SimpleFI webhook, the pending-payment
sweeper, the portal return confirmation, the fee-creation sync with SimpleFI,
the supersede race guard or a manual backoffice update. Each path must leave
the application in the same state, so they all go through this module:

- ``apply_fee_approval`` (sync) approves the payment and moves the application
  out of ``PENDING_FEE`` (into review, then through the flow's approval
  strategy) in a single commit, with the payment and application rows locked.
- ``notify_fee_approval`` (async) sends the application status email, only when
  this call performed the application transition.

Idempotency: the application transition happens only while the locked
application is still in ``PENDING_FEE``, so exactly one caller performs it and
sends the email. Replays (duplicate webhooks, a sweeper run after the webhook)
are no-ops. A fee payment that is already approved while its application is
still in ``PENDING_FEE`` is repaired by the next approval path that sees it.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from fastapi import HTTPException, status
from loguru import logger
from sqlmodel import Session, select

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus, PaymentType


@dataclass
class FeeApprovalResult:
    payment: Payments
    application: Applications | None
    # True only for the call that moved the application out of PENDING_FEE.
    application_transitioned: bool


class ApplicationFeeAlreadyPaidError(Exception):
    """Raised when a new fee checkout is requested but the previous one was paid.

    Carries the approval result so the async caller can send the status email.
    """

    def __init__(self, result: FeeApprovalResult) -> None:
        super().__init__("Application fee already paid")
        self.result = result


def apply_fee_approval(
    session: Session,
    payment_id: uuid.UUID,
    *,
    settlement_currency: str | None = None,
    rate: Decimal | None = None,
    source: str | None = None,
    amount_charged: Decimal | None = None,
) -> FeeApprovalResult:
    """Approve a fee payment and transition its application, then commit.

    Status and settlement fields are written only when the payment is not
    approved yet; ``amount_charged`` is filled only while it is missing. Callers decide
    which local payment states may be approved (closed payments are routed to
    manual review by the webhook, for example).
    """
    payment = session.exec(
        select(Payments)
        .where(Payments.id == payment_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    ).first()
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found"
        )
    if payment.payment_type != PaymentType.APPLICATION_FEE.value:
        raise ValueError(f"Payment {payment.id} is not an application fee")

    if payment.status != PaymentStatus.APPROVED.value:
        payment.status = PaymentStatus.APPROVED.value
        if settlement_currency is not None:
            payment.settlement_currency = settlement_currency
        if rate is not None:
            payment.rate = rate
        if source is not None:
            payment.source = source
    # Filled from the provider-verified value only while missing, also on a
    # replay of an already approved fee; a recorded value is never rewritten.
    from app.api.payment.crud import PaymentsCRUD

    PaymentsCRUD._record_amount_charged(payment, amount_charged)
    session.add(payment)
    # The approval strategy grants the fee as credit from the approved
    # payment (amount_charged, else amount), so it must be visible before the
    # transition below.
    session.flush()

    application: Applications | None = None
    transitioned = False
    if payment.application_id is not None:
        application = session.exec(
            select(Applications)
            .where(Applications.id == payment.application_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).first()

    if application is None:
        logger.warning("Fee payment {} has no associated application", payment.id)
    elif application.status != ApplicationStatus.PENDING_FEE.value:
        logger.info(
            "Fee payment {} approved; application {} already left pending_fee "
            "(status '{}')",
            payment.id,
            application.id,
            application.status,
        )
    else:
        from app.api.application.crud import applications_crud

        application.status = ApplicationStatus.IN_REVIEW.value
        session.add(application)
        session.flush()
        if application.human:
            applications_crud._apply_approval_strategy(
                session, application, application.human
            )
        transitioned = True

    session.commit()
    session.refresh(payment)
    if application is not None:
        session.refresh(application)
    if transitioned:
        logger.info(
            "Fee payment {} approved; application {} transitioned from pending_fee "
            "to '{}'",
            payment.id,
            application.id,
            application.status,
        )
    return FeeApprovalResult(
        payment=payment,
        application=application,
        application_transitioned=transitioned,
    )


async def notify_fee_approval(session: Session, result: FeeApprovalResult) -> None:
    """Send the application status email for the call that did the transition.

    Best-effort: the approval is already committed, and a retry of the caller
    would not transition again, so a delivery failure is logged, not raised.
    """
    application = result.application
    if not result.application_transitioned or application is None:
        return
    human = application.human
    if human is None:
        return
    from app.services.email_helpers import send_application_status_email

    try:
        await send_application_status_email(
            application,
            human,
            session,
            status_before=ApplicationStatus.PENDING_FEE.value,
        )
    except Exception:
        logger.exception(
            "Failed to send status email after fee approval for application {}",
            application.id,
        )


async def approve_fee_payment(
    session: Session,
    payment_id: uuid.UUID,
    *,
    settlement_currency: str | None = None,
    rate: Decimal | None = None,
    source: str | None = None,
    amount_charged: Decimal | None = None,
) -> FeeApprovalResult:
    """``apply_fee_approval`` followed by ``notify_fee_approval``."""
    result = apply_fee_approval(
        session,
        payment_id,
        settlement_currency=settlement_currency,
        rate=rate,
        source=source,
        amount_charged=amount_charged,
    )
    await notify_fee_approval(session, result)
    return result
