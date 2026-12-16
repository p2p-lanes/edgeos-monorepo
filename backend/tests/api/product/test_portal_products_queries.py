"""GET /products/portal/products stays cheap: the portal polls it.

Scoped to a popup it loads the catalog once, filters it by what the flow
offers and pages the rest. It no longer counts the catalog it then filters,
nor re-reads every active product of the popup to apply the flow's category
rule, and it validates a product a second time only to overlay a
translation. The answer is the one the per-step rules give (checked here
against a copy of them) and costs the same queries for any catalog size.
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api.product.crud import products_crud
from app.api.product.models import Products
from app.api.product.schemas import ProductPublic
from app.api.sales_flow.models import SalesFlows
from app.api.translation.service import (
    TRANSLATABLE_FIELDS,
    apply_translation_overlay,
    get_translations_bulk,
)
from app.core.security import create_access_token
from app.services.restrictions.offering import flow_offered_product_ids
from tests.api._portal_catalog_seed import CatalogTenant, seed_catalog_tenant

URL = "/api/v1/products/portal/products"


def _reference(
    db: Session, seeded: CatalogTenant, params: dict, lang: str | None
) -> dict:
    """The listing as the per-step rules give it, built the way it was."""
    # Unscoped requests read the popup's default flow.
    flow_id = params.get("sales_flow_id") or seeded.application_flow_ids[0]
    flow = db.get(SalesFlows, flow_id)
    every, _ = products_crud.find_by_popup(
        db,
        seeded.popup.id,
        skip=0,
        limit=1000,
        is_active=params.get("is_active"),
        category=params.get("category"),
    )
    offered = flow_offered_product_ids(db, flow.id, flow.popup_id)
    filtered = [p for p in every if p.id in offered]
    skip, limit = params.get("skip", 0), params.get("limit", 100)
    page = filtered[skip : skip + limit]
    translations = (
        get_translations_bulk(db, "product", [p.id for p in page], lang) if lang else {}
    )
    results = []
    for p in page:
        data = ProductPublic.model_validate(p).model_dump()
        if lang:
            data = apply_translation_overlay(
                data, translations.get(p.id), TRANSLATABLE_FIELDS["product"]
            )
        results.append(ProductPublic(**data).model_dump(mode="json"))
    return {
        "results": results,
        "paging": {"offset": skip, "limit": limit, "total": len(filtered)},
    }


def _vary(db: Session, seeded: CatalogTenant) -> None:
    """Products each rule treats differently: an uncurated ticket, an
    inactive and an upper-case merch item, and a category no step sells."""
    popup = seeded.popup
    for name, category, active in [
        ("Uncurated pass", "ticket", True),
        ("Old shirt", "merch", False),
        ("Cap", "MERCH", True),
        ("Parking", "misc", True),
    ]:
        db.add(
            Products(
                tenant_id=popup.tenant_id,
                popup_id=popup.id,
                name=name,
                slug=name.lower().replace(" ", "-"),
                price=Decimal(5),
                category=category,
                is_active=active,
            )
        )
    db.commit()


def _get(
    client: TestClient, seeded: CatalogTenant, params: dict, lang: str | None
) -> tuple[dict, list[str]]:
    token = create_access_token(subject=seeded.human.id, token_type="human")
    headers = {"Authorization": f"Bearer {token}"}
    if lang:
        headers["Accept-Language"] = lang
    params = {"popup_id": str(seeded.popup.id), **params}
    # Unmeasured first call: per-process caches (tenant credentials, engines)
    # warm up once and would skew whichever run goes first.
    assert client.get(URL, params=params, headers=headers).status_code == 200

    statements: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        response = client.get(URL, params=params, headers=headers)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    return response.json(), statements


@pytest.mark.parametrize(
    ("params", "lang"),
    [
        ({}, None),
        ({}, "es"),
        ({"is_active": True}, "es"),
        ({"category": "merch"}, None),
        ({"skip": 3, "limit": 4}, "es"),
        ({"flow": "direct"}, "es"),
    ],
)
def test_listing_matches_the_per_step_rules(
    client: TestClient, db: Session, params: dict, lang: str | None
) -> None:
    seeded = seed_catalog_tenant(db, 6)
    _vary(db, seeded)
    if params.pop("flow", None):
        params["sales_flow_id"] = str(seeded.direct_flow_ids[1])

    body, _ = _get(client, seeded, params, lang)

    # The listing has no defined order (the portal sorts products itself), so
    # two reads of the same catalog can return it in a different order. A page
    # is checked against the whole filtered catalog instead of a page of it.
    reference = _reference(db, seeded, {**params, "skip": 0, "limit": 1000}, lang)
    assert body["paging"]["total"] == reference["paging"]["total"]
    skip, limit = params.get("skip", 0), params.get("limit", 100)
    assert len(body["results"]) == len(reference["results"][skip : skip + limit])
    by_id = {p["id"]: p for p in reference["results"]}
    for product in body["results"]:
        assert product == by_id[product["id"]]
    assert len({p["id"] for p in body["results"]}) == len(body["results"])
    assert body["results"]


def test_query_count_does_not_grow_with_the_catalog(
    client: TestClient, db: Session
) -> None:
    few_body, few = _get(client, seed_catalog_tenant(db, 3), {}, "es")
    many_body, many = _get(client, seed_catalog_tenant(db, 25), {}, "es")

    assert many_body["paging"]["total"] > few_body["paging"]["total"]
    assert len(many) == len(few), (few, many)
    # The human, the flow, the popup, the catalog, the flow's steps and the
    # translations.
    assert len(many) <= 6, many
