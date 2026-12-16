"""Tests for popup create/update 409 error path — Phase 5 (T-5.1).

TDD: RED → GREEN.

Scenarios:
1. test_create_popup_409_on_same_tenant_slug_conflict — same-tenant duplicate slug → 409
2. test_create_popup_201_on_cross_tenant_slug — cross-tenant same slug → 201
3. test_create_popup_race_condition_returns_409_not_500 — IntegrityError injected → 409
4. test_update_popup_409_on_same_tenant_slug_conflict — update to existing same-tenant slug → 409
5. test_update_popup_race_condition_returns_409_not_500 — IntegrityError on update → 409
"""

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import Session, select

from app.api.approval_strategy.models import ApprovalStrategies
from app.api.base_field_config.models import BaseFieldConfigs
from app.api.form_section.models import FormSections
from app.api.human.models import Humans
from app.api.popup.schemas import PopupCreate, PopupUpdate
from app.api.sales_flow.models import SalesFlows
from app.api.shared.enums import SaleType
from app.api.tenant.models import Tenants
from app.core.security import create_access_token


def _admin_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_popup_payload(name: str) -> dict:
    """PopupCreate always generates slug from name via slugify(name). Pass a unique name."""
    return {
        "name": name,
        "sale_type": SaleType.direct.value,
    }


# ---------------------------------------------------------------------------
# Phase 5 — Popup 409 tests (T-5.1)
# ---------------------------------------------------------------------------


def test_create_popup_409_on_same_tenant_slug_conflict(
    client: TestClient,
    admin_token_tenant_a: str,
) -> None:
    """Create popup with same name (→ same slug) in same tenant twice → 409."""
    # slugify("Summer Slug Test A") → "summer-slug-test-a" (unique enough for test)
    unique_suffix = uuid.uuid4().hex[:6]
    name = f"Slug Conflict {unique_suffix}"

    response1 = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(name),
    )
    assert response1.status_code == 201, response1.text

    response2 = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(name),
    )

    assert response2.status_code == 409, response2.text
    body = response2.json()
    assert "slug" in body["detail"].lower()


def _sidebar_config(*links: dict) -> dict:
    return {
        "layout": [
            {
                "id": "useful-links",
                "type": "section",
                "title": "Useful links",
                "items": [],
                "links": list(links),
            }
        ],
        "hidden_items": [],
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "javascript:alert(1)"},
        {"url": "http://example.com"},
        {"url": "//example.com"},
        {"url": "https:///example.com"},
        {"url": "https://user:secret@example.com"},
        {"url": "https://@example.com"},
        {"url": "https://example.com:99999"},
        {"url": "https://example.com\\other.example"},
        {"url": "https://example.com/\npage"},
        {"url": "https://example.com/" + "a" * 2048},
        {"label": "   "},
        {"label": "a" * 81},
        {"icon": "unsupported"},
    ],
)
def test_sidebar_links_validate_on_create_and_update(changes: dict) -> None:
    link = {"id": "housing", "label": "Housing", "url": "https://example.com"}
    config = _sidebar_config(link | changes)

    with pytest.raises(ValidationError):
        PopupCreate(
            **_create_popup_payload("Sidebar validation"), sidebar_config=config
        )
    with pytest.raises(ValidationError):
        PopupUpdate(sidebar_config=config)


def test_sidebar_config_is_admin_only(
    client: TestClient,
    admin_token_tenant_a: str,
    operator_token_tenant_a: str,
    admin_token_tenant_b: str,
    tenant_a: Tenants,
    db: Session,
) -> None:
    popup = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json={
            **_create_popup_payload(f"Sidebar {uuid.uuid4().hex[:8]}"),
            "status": "active",
        },
    )
    assert popup.status_code == 201, popup.text
    popup_id = popup.json()["id"]
    config = _sidebar_config(
        {
            "id": "housing",
            "label": "Housing",
            "url": "https://housing.example.com/?popup=test#listings",
            "icon": "house",
        },
        {"id": "venue", "label": "Venue", "url": "https://example.com"},
    )

    operator_response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(operator_token_tenant_a),
        json={"sidebar_config": config},
    )
    assert operator_response.status_code == 403, operator_response.text

    wrong_tenant_response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(admin_token_tenant_b),
        json={"sidebar_config": config},
    )
    assert wrong_tenant_response.status_code == 404, wrong_tenant_response.text

    invalid_response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(admin_token_tenant_a),
        json={
            "sidebar_config": _sidebar_config(
                {"id": "bad", "label": "Invalid", "url": "http://example.com"}
            )
        },
    )
    assert invalid_response.status_code == 422, invalid_response.text

    admin_response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(admin_token_tenant_a),
        json={"sidebar_config": config},
    )
    assert admin_response.status_code == 200, admin_response.text
    assert admin_response.json()["sidebar_config"] == config

    reload_response = client.get(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(admin_token_tenant_a),
    )
    assert reload_response.status_code == 200, reload_response.text
    assert reload_response.json()["sidebar_config"] == config

    human = Humans(tenant_id=tenant_a.id, email=f"{uuid.uuid4().hex}@test.com")
    db.add(human)
    db.commit()
    portal_response = client.get(
        f"/api/v1/popups/portal/{popup.json()['slug']}",
        headers=_admin_headers(
            create_access_token(subject=human.id, token_type="human")
        ),
    )
    assert portal_response.status_code == 200, portal_response.text
    assert portal_response.json()["custom_home_enabled"] is False
    assert portal_response.json()["sidebar_config"] == config


def test_create_popup_201_on_cross_tenant_slug(
    client: TestClient,
    admin_token_tenant_a: str,
    admin_token_tenant_b: str,
) -> None:
    """Tenant A and tenant B both create popup with same name (→ same slug) → both 201."""
    unique_suffix = uuid.uuid4().hex[:6]
    shared_name = f"Cross Tenant Popup {unique_suffix}"

    response_a = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(shared_name),
    )
    assert response_a.status_code == 201, response_a.text

    response_b = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_b),
        json=_create_popup_payload(shared_name),
    )
    assert response_b.status_code == 201, response_b.text


def test_create_popup_race_condition_returns_409_not_500(
    client: TestClient,
    admin_token_tenant_a: str,
) -> None:
    """IntegrityError from crud.create is translated to 409, not 500."""
    from sqlalchemy.exc import IntegrityError

    from app.api.popup import crud as popup_crud

    unique_suffix = uuid.uuid4().hex[:6]
    integrity_error = IntegrityError(
        statement="INSERT INTO popups",
        params={},
        orig=Exception(
            'duplicate key value violates unique constraint "uq_popups_tenant_slug"'
        ),
    )

    with patch.object(popup_crud, "create", side_effect=integrity_error):
        response = client.post(
            "/api/v1/popups",
            headers=_admin_headers(admin_token_tenant_a),
            json=_create_popup_payload(f"Race Condition Popup {unique_suffix}"),
        )

    assert response.status_code == 409, response.text
    body = response.json()
    assert "slug" in body["detail"].lower()


def test_update_popup_409_on_same_tenant_slug_conflict(
    client: TestClient,
    admin_token_tenant_a: str,
) -> None:
    """Update popup slug to the slug of another existing popup in same tenant → 409."""
    unique_suffix = uuid.uuid4().hex[:6]

    # Create popup A — slug will be "existing-popup-<suffix>"
    response1 = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(f"Existing Popup {unique_suffix}"),
    )
    assert response1.status_code == 201, response1.text
    slug_a = response1.json()["slug"]  # the actual generated slug

    # Create popup B — slug will be different
    response2 = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(f"Target Popup {unique_suffix}"),
    )
    assert response2.status_code == 201, response2.text
    popup_b_id = response2.json()["id"]

    # Try to PATCH popup B's slug to popup A's slug → should 409
    response3 = client.patch(
        f"/api/v1/popups/{popup_b_id}",
        headers=_admin_headers(admin_token_tenant_a),
        json={"slug": slug_a},
    )

    assert response3.status_code == 409, response3.text
    body = response3.json()
    assert "slug" in body["detail"].lower()


def test_update_popup_race_condition_returns_409_not_500(
    client: TestClient,
    admin_token_tenant_a: str,
) -> None:
    """IntegrityError from crud.update is translated to 409, not 500."""
    from sqlalchemy.exc import IntegrityError

    from app.api.popup import crud as popup_crud

    unique_suffix = uuid.uuid4().hex[:6]

    response1 = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json=_create_popup_payload(f"Update Race Popup {unique_suffix}"),
    )
    assert response1.status_code == 201, response1.text
    popup_id = response1.json()["id"]

    integrity_error = IntegrityError(
        statement="UPDATE popups",
        params={},
        orig=Exception(
            'duplicate key value violates unique constraint "uq_popups_tenant_slug"'
        ),
    )

    with patch.object(popup_crud, "update", side_effect=integrity_error):
        response2 = client.patch(
            f"/api/v1/popups/{popup_id}",
            headers=_admin_headers(admin_token_tenant_a),
            json={"slug": f"new-race-slug-{unique_suffix}"},
        )

    assert response2.status_code == 409, response2.text
    body = response2.json()
    assert "slug" in body["detail"].lower()


def test_unchanged_direct_popup_with_application_sibling_saves_without_reseeding(
    client: TestClient,
    db: Session,
    admin_token_tenant_a: str,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    popup_response = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json={"name": f"Mixed Flow Popup {suffix}", "sale_type": "direct"},
    )
    assert popup_response.status_code == 201, popup_response.text
    popup_id = popup_response.json()["id"]

    flow_response = client.post(
        "/api/v1/sales-flows",
        headers=_admin_headers(admin_token_tenant_a),
        json={
            "popup_id": popup_id,
            "slug": f"apply-{suffix}",
            "name": "Apply",
            "type": "application",
        },
    )
    assert flow_response.status_code == 201, flow_response.text
    application_flow_id = uuid.UUID(flow_response.json()["id"])

    response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_admin_headers(admin_token_tenant_a),
        json={"name": popup_response.json()["name"]},
    )

    assert response.status_code == 200, response.text
    popup_uuid = uuid.UUID(popup_id)
    direct_flow = db.exec(
        select(SalesFlows).where(
            SalesFlows.popup_id == popup_uuid,
            SalesFlows.type == "direct",
        )
    ).one()
    strategies = db.exec(
        select(ApprovalStrategies).where(ApprovalStrategies.popup_id == popup_uuid)
    ).all()
    assert [strategy.sales_flow_id for strategy in strategies] == [None]
    assert direct_flow.id not in {strategy.sales_flow_id for strategy in strategies}
    assert db.exec(
        select(FormSections).where(FormSections.sales_flow_id == application_flow_id)
    ).first()
    assert db.exec(
        select(BaseFieldConfigs).where(
            BaseFieldConfigs.sales_flow_id == application_flow_id
        )
    ).first()
    assert (
        db.exec(
            select(FormSections).where(FormSections.sales_flow_id == direct_flow.id)
        ).first()
        is None
    )
