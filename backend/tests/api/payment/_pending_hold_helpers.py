"""Shared setup helpers for the pending-payment hold/supersede/release tests."""

import uuid
from decimal import Decimal
from unittest.mock import MagicMock

from sqlmodel import Session

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.coupon.models import Coupons
from app.api.human.models import Humans
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentSource, PaymentStatus
from app.api.popup.models import Popups
from app.api.shared.enums import SaleType
from app.api.tenant.models import Tenants
from app.services.simplefi.client import CancelOutcome
from tests._flow_helpers import (
    application_flow_id,
    coupon_flow_id,
    provision_default_flow,
)
from tests._simplefi import TEST_SIMPLEFI_API_KEY


def _persist(db: Session, obj, commit: bool):
    db.add(obj)
    if commit:
        db.commit()
        db.refresh(obj)
    else:
        db.flush()
    return obj


def make_popup(
    db: Session,
    tenant: Tenants,
    *,
    slug_prefix: str = "hold",
    signing_secret: str | None = None,
    commit: bool = False,
) -> Popups:
    popup = Popups(
        tenant_id=tenant.id,
        name=f"Hold Test Popup {slug_prefix}",
        slug=f"{slug_prefix}-{uuid.uuid4().hex[:6]}",
        sale_type=SaleType.direct.value,
        status="active",
        simplefi_api_key=TEST_SIMPLEFI_API_KEY,
        currency="ARS",
        open_checkout_signing_secret=signing_secret,
    )
    return _persist(db, popup, commit)


def make_human(
    db: Session, tenant: Tenants, *, email: str | None = None, commit: bool = False
) -> Humans:
    human = Humans(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=email or f"hold-{uuid.uuid4().hex[:8]}@example.com",
        first_name="Test",
        last_name="User",
    )
    return _persist(db, human, commit)


def make_application(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    human: Humans,
    *,
    commit: bool = False,
) -> Applications:
    application = Applications(
        sales_flow_id=application_flow_id(db, popup.id),
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        human_id=human.id,
        status=ApplicationStatus.ACCEPTED.value,
        referral="test",
    )
    return _persist(db, application, commit)


def make_coupon(
    db: Session, popup: Popups, *, current_uses: int = 2, max_uses: int = 5
) -> Coupons:
    coupon = Coupons(
        sales_flow_id=coupon_flow_id(db, popup.id),
        id=uuid.uuid4(),
        tenant_id=popup.tenant_id,
        popup_id=popup.id,
        code=f"HOLD{uuid.uuid4().hex[:6].upper()}",
        discount_value=10,
        is_active=True,
        current_uses=current_uses,
        max_uses=max_uses,
    )
    return _persist(db, coupon, commit=False)


def make_pending_payment(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    *,
    coupon: Coupons | None = None,
    application_id: uuid.UUID | None = None,
    buyer_email: str | None = None,
    is_installment_plan: bool = False,
    external_id: str | None = None,
    with_default_flow: bool = False,
) -> Payments:
    """Commit a PENDING SimpleFI payment.

    Open-checkout payments (no application) carry the buyer email in
    ``buyer_snapshot['buyer_email']``, the key the supersede lookup uses.
    """
    sales_flow_id = None
    if with_default_flow:
        sales_flow_id = provision_default_flow(db, popup, sale_type=popup.sale_type).id
    payment = Payments(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        sales_flow_id=sales_flow_id,
        application_id=application_id,
        status=PaymentStatus.PENDING.value,
        amount=Decimal("100"),
        currency="ARS",
        source=PaymentSource.SIMPLEFI.value,
        coupon_id=coupon.id if coupon else None,
        coupon_code=coupon.code if coupon else None,
        is_installment_plan=is_installment_plan,
        external_id=external_id or f"ext-{uuid.uuid4().hex[:12]}",
    )
    if buyer_email:
        payment.buyer_snapshot = {"buyer_email": buyer_email.lower()}
    return _persist(db, payment, commit=True)


def cancel_client(
    outcome: CancelOutcome = CancelOutcome.CANCELED,
    *,
    error: Exception | None = None,
) -> MagicMock:
    """A SimpleFI client double whose cancel returns ``outcome`` or raises."""
    client = MagicMock()
    if error is not None:
        client.cancel_payment_request.side_effect = error
    else:
        client.cancel_payment_request.return_value = outcome
    return client


def fresh_coupon_uses(db: Session, coupon_id: uuid.UUID) -> int:
    db.expire_all()
    coupon = db.get(Coupons, coupon_id)
    assert coupon is not None
    return coupon.current_uses


def fresh_payment_status(db: Session, payment_id: uuid.UUID) -> str:
    db.expire_all()
    payment = db.get(Payments, payment_id)
    assert payment is not None
    return str(payment.status)
