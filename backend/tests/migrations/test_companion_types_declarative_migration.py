"""Attendee categories schema and the per-flow category key uniqueness."""

import uuid

import pytest
from sqlmodel import Session, text

from app.api.popup.models import Popups
from app.api.tenant.models import Tenants


def test_attendee_categories_table_has_expected_columns(db: Session) -> None:
    """The attendee_categories table exists and has the required columns."""
    result = db.exec(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'attendee_categories' "
            "ORDER BY column_name"
        )
    ).all()
    columns = {row[0] for row in result}
    required = {
        "id",
        "tenant_id",
        "popup_id",
        "sales_flow_id",
        "key",
        "is_primary",
        "sort_order",
        "max_per_application",
        "required_fields",
        "display_meta",
        "created_at",
        "updated_at",
        "deleted_at",
    }
    assert required.issubset(columns), f"Missing columns: {required - columns}"
    assert "enabled_in_passes_flow" not in columns


# ---------------------------------------------------------------------------
# Scenario: attendees.category_id FK column exists (nullable in PR 1)
# ---------------------------------------------------------------------------


def test_attendees_category_id_column_exists(db: Session) -> None:
    """attendees.category_id column exists.

    In PR 1, the column is nullable — NOT NULL enforcement is deferred to PR 2
    when the legacy attendees.category string column is dropped.
    """
    result = db.exec(
        text(
            "SELECT column_name, is_nullable "
            "FROM information_schema.columns "
            "WHERE table_name = 'attendees' AND column_name = 'category_id'"
        )
    ).first()
    assert result is not None, "attendees.category_id column does not exist"
    # PR 1: column is nullable; NOT NULL is enforced in PR 2
    assert result[1] == "YES", "attendees.category_id should be nullable in PR 1"


# ---------------------------------------------------------------------------
# Scenario: products.attendee_category_id FK column exists and is NULLABLE
# ---------------------------------------------------------------------------


def test_products_attendee_category_id_column_exists_nullable(db: Session) -> None:
    """products.attendee_category_id column exists and is nullable."""
    result = db.exec(
        text(
            "SELECT column_name, is_nullable "
            "FROM information_schema.columns "
            "WHERE table_name = 'products' AND column_name = 'attendee_category_id'"
        )
    ).first()
    assert result is not None, "products.attendee_category_id column does not exist"
    assert result[1] == "YES", "products.attendee_category_id should be nullable"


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
