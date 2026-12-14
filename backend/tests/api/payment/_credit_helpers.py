"""Shared setup helpers for the application-credit payment tests."""

import uuid
from decimal import Decimal
from typing import Any

from sqlmodel import Session, select

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import Attendees
from app.api.audit_log.constants import AuditEntityType
from app.api.audit_log.models import AuditLog
from app.api.human.models import Humans
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus
from app.api.popup.models import Popups
from app.api.product.models import Products
from app.api.shared.enums import SaleType
from app.api.tenant.models import Tenants
from tests._flow_helpers import application_flow_id


def make_popup(db: Session, tenant: Tenants, **overrides: Any) -> Popups:
    suffix = uuid.uuid4().hex[:6]
    fields: dict[str, Any] = {
        "tenant_id": tenant.id,
        "name": f"Credit Popup {suffix}",
        "slug": f"credit-{suffix}",
        "sale_type": SaleType.application.value,
        "status": "active",
        "currency": "USD",
        "edit_passes_enabled": True,
        **overrides,
    }
    popup = Popups(**fields)
    db.add(popup)
    db.flush()
    return popup


def make_human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        tenant_id=tenant.id,
        email=f"credit-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Credit",
        last_name="Test",
    )
    db.add(human)
    db.flush()
    return human


def make_application(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    human: Humans,
    *,
    credit: Decimal = Decimal("0"),
    status: ApplicationStatus = ApplicationStatus.ACCEPTED,
) -> Applications:
    application = Applications(
        sales_flow_id=application_flow_id(db, popup.id),
        tenant_id=tenant.id,
        popup_id=popup.id,
        human_id=human.id,
        status=status.value,
        credit=credit,
    )
    db.add(application)
    db.flush()
    return application


def make_attendee(
    db: Session, tenant: Tenants, popup: Popups, application: Applications
) -> Attendees:
    suffix = uuid.uuid4().hex[:6]
    attendee = Attendees(
        tenant_id=tenant.id,
        application_id=application.id,
        popup_id=popup.id,
        name=f"Attendee {suffix}",
        category="main",
        email=f"att-{suffix}@test.com",
    )
    db.add(attendee)
    db.flush()
    return attendee


def make_product(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    *,
    price: Decimal,
    discountable: bool = True,
) -> Products:
    slug = uuid.uuid4().hex[:8]
    product = Products(
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"Week Pass {slug[:4]}",
        slug=slug,
        price=price,
        currency="USD",
        category="ticket",
        duration_type="week",
        discountable=discountable,
    )
    db.add(product)
    db.flush()
    return product


def make_pending_payment(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    application: Applications,
    *,
    amount: Decimal = Decimal("50"),
    credit_applied: Decimal = Decimal("0"),
    **overrides: Any,
) -> Payments:
    """Commit a PENDING payment; ``credit_applied`` simulates a prior debit."""
    payment = Payments(
        tenant_id=tenant.id,
        application_id=application.id,
        popup_id=popup.id,
        status=PaymentStatus.PENDING.value,
        amount=amount,
        currency="USD",
        external_id=f"sf-{uuid.uuid4().hex[:8]}",
        credit_applied=credit_applied,
        **overrides,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def credit_audit_entries(
    db: Session, human_id: uuid.UUID, action: str
) -> list[AuditLog]:
    db.expire_all()
    return list(
        db.exec(
            select(AuditLog).where(
                AuditLog.entity_type == AuditEntityType.HUMAN,
                AuditLog.entity_id == human_id,
                AuditLog.action == action,
            )
        ).all()
    )


def fresh_credit(db: Session, application_id: uuid.UUID) -> Decimal:
    db.expire_all()
    application = db.get(Applications, application_id)
    assert application is not None
    return Decimal(str(application.credit)) if application.credit else Decimal("0")
