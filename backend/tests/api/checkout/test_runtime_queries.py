"""GET /checkout/{slug}/{flow_slug}/runtime reads each table once.

The runtime used to count the buyer form's sections and fields it then
loaded, load both again to build the form schema, read the flow's steps
twice (for the catalog and for the buyer) and the translations once per
entity type. Each is read once now, so the count is flat whatever the size
of the catalog and the form, and the payload is the one the per-entity
readers give (checked here against them).
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.api.checkout.crud import runtime_for_slug
from app.api.form_field.crud import form_fields_crud
from app.api.form_section.crud import form_sections_crud
from app.api.human.schemas import AuthenticatedHuman
from app.api.popup.models import Popups
from app.api.product.models import Products
from app.api.sales_flow.models import SalesFlows
from app.api.ticketing_step.crud import ticketing_steps_crud
from app.api.translation.service import (
    TRANSLATABLE_FIELDS,
    get_translations_bulk,
    get_translations_for_entity,
)
from app.services.restrictions.offering import flow_offered_product_ids
from tests.api._portal_catalog_seed import CatalogTenant, seed_catalog_tenant


def _translated(data: dict, translation: dict | None, entity_type: str) -> dict:
    for key in TRANSLATABLE_FIELDS[entity_type]:
        if translation and key in translation:
            data[key] = translation[key]
    return data


def _reference(
    db: Session, popup: Popups, flow: SalesFlows, lang: str | None, preview: bool
) -> dict:
    """The parts of the payload this change touches, from per-entity reads."""

    def bulk(entity_type: str, ids: list[uuid.UUID]) -> dict:
        return get_translations_bulk(db, entity_type, ids, lang) if lang else {}

    offered = flow_offered_product_ids(db, flow.id, popup.id)
    products = [
        p
        for p in db.exec(
            select(Products).where(
                Products.popup_id == popup.id,
                Products.is_active == True,  # noqa: E712
                Products.deleted_at.is_(None),  # type: ignore[attr-defined]
            )
        ).all()
        if p.id in offered
    ]
    sections, _ = form_sections_crud.find_by_flow(db, flow.id, limit=None)
    fields, _ = form_fields_crud.find_by_flow(db, flow.id, skip=0, limit=1000)
    steps = (
        ticketing_steps_crud.find_by_flow(db, flow.id, limit=1000)[0]
        if preview
        else ticketing_steps_crud.find_portal_by_flow(db, flow.id)
    )
    product_tr = bulk("product", [p.id for p in products])
    step_tr = bulk("ticketing_step", [s.id for s in steps])
    field_tr = bulk("form_field", [f.id for f in fields])
    section_tr = bulk("form_section", [s.id for s in sections])
    popup_tr = (
        get_translations_for_entity(db, "popup", popup.id, lang) if lang else None
    )

    schema = form_fields_crud.build_schema_for_flow(db, popup.id, flow.id)
    for f in fields:
        entry = schema["custom_fields"].get(f.name)
        if entry and f.id in field_tr:
            _translated(entry, field_tr[f.id], "form_field")
    for section in schema["sections"]:
        _translated(section, section_tr.get(uuid.UUID(section["id"])), "form_section")

    return {
        "popup_name": (popup_tr or {}).get("name", popup.name),
        # The runtime does not order its catalog (neither did the old code),
        # so the products are compared as a set.
        "products": sorted(
            (str(p.id), (product_tr.get(p.id) or {}).get("name", p.name))
            for p in products
        ),
        "steps": [
            (str(s.id), (step_tr.get(s.id) or {}).get("title", s.title)) for s in steps
        ],
        "buyer_form": [
            (
                str(s.id),
                (section_tr.get(s.id) or {}).get("label", s.label),
                [
                    (str(f.id), (field_tr.get(f.id) or {}).get("label", f.label))
                    for f in sorted(fields, key=lambda f: f.position)
                    if f.section_id == s.id
                ],
            )
            for s in sections
            if not s.hidden
        ],
        "form_schema": schema,
    }


def _actual(payload: dict) -> dict:
    return {
        "popup_name": payload["popup"]["name"],
        "products": sorted((p["id"], p["name"]) for p in payload["products"]),
        "steps": [(s["id"], s["title"]) for s in payload["ticketing_steps"]],
        "buyer_form": [
            (s["id"], s["label"], [(f["id"], f["label"]) for f in s["form_fields"]])
            for s in payload["buyer_form"]
        ],
        "form_schema": payload["form_schema"],
    }


@pytest.mark.parametrize("lang", [None, "es"])
@pytest.mark.parametrize("preview", [False, True])
def test_runtime_matches_the_per_entity_reads(
    test_engine, db: Session, lang: str | None, preview: bool
) -> None:
    seeded = seed_catalog_tenant(db, 6)
    flow = seeded.checkout_flow
    human = AuthenticatedHuman.model_validate(seeded.human)

    with Session(test_engine) as session:
        payload = runtime_for_slug(
            session,
            seeded.popup.slug,
            seeded.tenant.id,
            flow.slug,
            lang,
            human,
            preview,
        ).model_dump(mode="json")

    expected = _reference(db, seeded.popup, flow, lang, preview)
    assert _actual(payload) == expected
    assert expected["products"] and expected["steps"] and expected["buyer_form"]


def _statements(client: TestClient, seeded: CatalogTenant) -> tuple[dict, list[str]]:
    url = f"/api/v1/checkout/{seeded.popup.slug}/{seeded.checkout_flow.slug}/runtime"
    headers = {"X-Tenant-Id": str(seeded.tenant.id), "Accept-Language": "es"}
    # Unmeasured first call: per-process caches warm up once and would skew
    # whichever run goes first.
    assert client.get(url, headers=headers).status_code == 200

    statements: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        response = client.get(url, headers=headers)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    return response.json(), statements


def test_query_count_does_not_grow_with_the_catalog_or_the_form(
    client: TestClient, db: Session
) -> None:
    few_body, few = _statements(client, seed_catalog_tenant(db, 3))
    many_body, many = _statements(client, seed_catalog_tenant(db, 15))

    assert len(many_body["products"]) > len(few_body["products"])
    assert len(many_body["buyer_form"]) > len(few_body["buyer_form"])
    assert len(many) == len(few), (few, many)
    # Tenant, popup, flow, products, steps, sections, fields, attendee
    # categories, translations and base field configs.
    assert len(many) <= 10, many
