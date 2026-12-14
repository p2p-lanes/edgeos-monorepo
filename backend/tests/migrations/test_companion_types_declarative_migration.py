"""Attendee categories schema and the per-flow category key uniqueness."""

import uuid

import pytest
from sqlmodel import Session

from app.api.popup.models import Popups
from app.api.tenant.models import Tenants

# ---------------------------------------------------------------------------
# Scenario: unique constraint enforced (sales_flow_id, key)
# ---------------------------------------------------------------------------


def test_unique_sales_flow_key_constraint_enforced(
    db: Session,
    popup_tenant_a: Popups,
    tenant_a: Tenants,
) -> None:
    """Inserting two categories with the same flow key raises IntegrityError."""
    from sqlalchemy.exc import IntegrityError

    from app.api.attendee_category.models import AttendeeCategories
    from tests._flow_helpers import default_flow_id

    unique = uuid.uuid4().hex[:8]
    key = f"unique_test_{unique}"
    flow_id = default_flow_id(db, popup_tenant_a.id)

    cat1 = AttendeeCategories(
        tenant_id=tenant_a.id,
        popup_id=popup_tenant_a.id,
        sales_flow_id=flow_id,
        key=key,
        is_primary=False,
        sort_order=0,
        required_fields=[],
        display_meta={},
    )
    db.add(cat1)
    db.commit()

    cat2 = AttendeeCategories(
        tenant_id=tenant_a.id,
        popup_id=popup_tenant_a.id,
        sales_flow_id=flow_id,
        key=key,
        is_primary=False,
        sort_order=0,
        required_fields=[],
        display_meta={},
    )
    db.add(cat2)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Cleanup
    db.delete(cat1)
    db.commit()
