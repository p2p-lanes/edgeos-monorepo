"""The categories endpoint lists what UI selects can offer, and nothing else.

Blank categories cannot reach it: the database rejects them since
ck_products_category_not_blank, which the last test pins.
"""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.api.popup.models import Popups
from app.api.product.models import Products


def _product(db: Session, popup: Popups, category: str, **fields) -> None:
    db.add(
        Products(
            tenant_id=popup.tenant_id,
            popup_id=popup.id,
            name=f"categories-{uuid.uuid4().hex[:8]}",
            slug=f"categories-{uuid.uuid4().hex[:8]}",
            price=10,
            category=category,
            **fields,
        )
    )


def test_categories_are_distinct_sorted_and_skip_inactive_and_deleted(
    client: TestClient,
    db: Session,
    popup_tenant_a: Popups,
    popup_tenant_b: Popups,
) -> None:
    for category in ("ticket", "merch", "ticket"):
        _product(db, popup_tenant_a, category)
    _product(db, popup_tenant_a, "archived", is_active=False)
    _product(db, popup_tenant_a, "removed", deleted_at=datetime.now(UTC))
    _product(db, popup_tenant_b, "other-gathering")
    db.commit()

    response = client.get(
        "/api/v1/products/categories", params={"popup_id": str(popup_tenant_a.id)}
    )

    assert response.status_code == 200
    categories = response.json()
    assert categories == sorted(set(categories))
    assert {"merch", "ticket"} <= set(categories)
    assert not {"archived", "removed", "other-gathering"} & set(categories)


@pytest.mark.parametrize("category", ["", "   "])
def test_database_rejects_a_blank_category(
    db: Session, popup_tenant_a: Popups, category: str
) -> None:
    _product(db, popup_tenant_a, category)
    with pytest.raises(IntegrityError, match="ck_products_category_not_blank"):
        db.commit()
    db.rollback()
