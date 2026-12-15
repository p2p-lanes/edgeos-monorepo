"""The portal flow listings price every flow in one batch.

`GET /sales-flows/portal` and `/portal/direct` used to run three queries per
listed flow to work out its price summary. They now read each table once, so
the count stays flat however many flows a gathering has, and the summaries
are the ones the per-flow rules give (checked here against a copy of them).
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.api.attendee_category.models import AttendeeCategories
from app.api.popup.models import Popups
from app.api.product.models import Products
from app.api.sales_flow.models import SalesFlows
from app.api.sales_flow.schemas import SalesFlowPriceSummary, SalesFlowType
from app.api.ticketing_step.models import TicketingSteps
from app.core.security import create_access_token
from app.services.restrictions.offering import flow_offered_product_ids
from tests.api._portal_catalog_seed import CatalogTenant, seed_catalog_tenant

LISTINGS = ["/api/v1/sales-flows/portal", "/api/v1/sales-flows/portal/direct"]


def _reference_summary(db: Session, flow: SalesFlows) -> dict | None:
    """The per-flow price summary rules, as they read before batching."""
    if flow.type == SalesFlowType.application:
        primary = db.exec(
            select(AttendeeCategories.id).where(
                AttendeeCategories.sales_flow_id == flow.id,
                AttendeeCategories.is_primary == True,  # noqa: E712
                AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
            )
        ).first()
        if primary is None:
            return None
        product_ids = set()
        for step in db.exec(
            select(TicketingSteps).where(
                TicketingSteps.sales_flow_id == flow.id,
                TicketingSteps.is_enabled == True,  # noqa: E712
                TicketingSteps.template == "ticket-select",
            )
        ).all():
            for section in (step.template_config or {}).get("sections", []):
                roles = section.get("attendee_categories")
                if roles is not None and str(primary) not in roles:
                    continue
                product_ids |= {str(i) for i in section.get("product_ids", [])}
        if not product_ids:
            return None
        prices = list(
            db.exec(
                select(Products.price).where(
                    Products.id.in_(product_ids),  # type: ignore[attr-defined]
                    Products.popup_id == flow.popup_id,
                    Products.category == "ticket",
                    Products.is_active == True,  # noqa: E712
                    Products.deleted_at.is_(None),  # type: ignore[attr-defined]
                    Products.price > 0,
                )
            ).all()
        )
    else:
        offered = flow_offered_product_ids(db, flow.id, flow.popup_id)
        if not offered:
            return None
        rows = db.exec(
            select(Products.price, Products.category).where(
                Products.id.in_(offered),  # type: ignore[attr-defined]
                Products.is_active == True,  # noqa: E712
                Products.deleted_at.is_(None),  # type: ignore[attr-defined]
            )
        ).all()
        if not rows or any(category == "patreon" for _, category in rows):
            return None
        prices = [price for price, _ in rows]
    if not prices:
        return None
    amount = min(prices)
    return SalesFlowPriceSummary(
        amount=amount,
        currency=db.get(Popups, flow.popup_id).currency,
        kind="fixed" if all(p == amount for p in prices) else "from",
    ).model_dump(mode="json")


def _vary(db: Session, seeded: CatalogTenant) -> None:
    """Cover each branch: a patron product, free and foreign tickets, a flow
    without a primary role, and direct flows with and without a patron step."""
    popup = seeded.popup
    db.add_all(
        [
            Products(
                tenant_id=popup.tenant_id,
                popup_id=popup.id,
                name="Patron",
                slug="patron",
                price=Decimal(0),
                category="patreon",
            ),
            Products(
                tenant_id=popup.tenant_id,
                popup_id=popup.id,
                name="Free pass",
                slug="free-pass",
                price=Decimal(0),
                category="ticket",
            ),
        ]
    )
    for i, flow_id in enumerate(seeded.direct_flow_ids):
        if i % 2:
            patron = db.exec(
                select(TicketingSteps).where(
                    TicketingSteps.sales_flow_id == flow_id,
                    TicketingSteps.product_category == "patreon",
                )
            ).one()
            patron.is_enabled = False
            db.add(patron)
    flow_without_primary = seeded.application_flow_ids[1]
    primary = db.exec(
        select(AttendeeCategories).where(
            AttendeeCategories.sales_flow_id == flow_without_primary,
            AttendeeCategories.is_primary == True,  # noqa: E712
        )
    ).one()
    primary.deleted_at = datetime.now(UTC)
    db.add(primary)
    db.commit()


def _listing(
    client: TestClient, seeded: CatalogTenant, url: str
) -> tuple[list[dict], list[str]]:
    token = create_access_token(subject=seeded.human.id, token_type="human")
    headers = {"Authorization": f"Bearer {token}"}
    params = {"popup_id": str(seeded.popup.id)}
    # Unmeasured first call: per-process caches (tenant credentials, engines)
    # warm up once and would skew whichever run goes first.
    assert client.get(url, params=params, headers=headers).status_code == 200

    statements: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        response = client.get(url, params=params, headers=headers)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    return response.json()["results"], statements


@pytest.mark.parametrize("url", LISTINGS)
def test_price_summaries_match_the_per_flow_rules(
    client: TestClient, db: Session, url: str
) -> None:
    seeded = seed_catalog_tenant(db, 6)
    _vary(db, seeded)
    results, _ = _listing(client, seeded, url)

    assert len(results) == 6 if url.endswith("direct") else 7
    kinds = set()
    for result in results:
        flow = db.get(SalesFlows, result["id"])
        assert result["price_summary"] == _reference_summary(db, flow), flow.slug
        kinds.add((result["price_summary"] or {}).get("kind"))
    # The seed reaches the no-price branch and at least one priced one.
    assert None in kinds and kinds - {None}


@pytest.mark.parametrize("url", LISTINGS)
def test_query_count_does_not_grow_with_the_number_of_flows(
    client: TestClient, db: Session, url: str
) -> None:
    few_results, few = _listing(client, seed_catalog_tenant(db, 3), url)
    many_results, many = _listing(client, seed_catalog_tenant(db, 12), url)

    assert len(many_results) > len(few_results)
    assert any(r["price_summary"] for r in many_results)
    assert len(many) == len(few), (few, many)
    assert len(many) <= 7, many
