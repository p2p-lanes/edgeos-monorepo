"""Popup-scoped reads answer 404 for another tenant's popup.

A user of tenant B asking for tenant A's popup must get the same 404 that
``GET /popups/{id}`` gives, never an empty 200: RLS already hides the rows,
but a 200 confirms to the caller that the id belongs to a real popup.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from app.core.security import create_access_token


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def human_tenant_b(db: Session, tenant_b: Tenants) -> Humans:
    human = Humans(
        tenant_id=tenant_b.id,
        email=f"scoping-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Scope",
        last_name="Tester",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


@pytest.fixture(scope="module")
def human_token_tenant_b(human_tenant_b: Humans) -> str:
    return create_access_token(subject=human_tenant_b.id, token_type="human")


# --- Backoffice -------------------------------------------------------------


@pytest.mark.parametrize(
    "token_fixture", ["admin_token_tenant_b", "viewer_token_tenant_b"]
)
def test_backoffice_list_categories_foreign_popup_is_404(
    client: TestClient,
    request: pytest.FixtureRequest,
    token_fixture: str,
    popup_tenant_a: Popups,
) -> None:
    token = request.getfixturevalue(token_fixture)
    resp = client.get(
        f"/api/v1/popups/{popup_tenant_a.id}/attendee-categories",
        headers=_bearer(token),
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Popup not found"


def test_backoffice_list_categories_matches_get_popup(
    client: TestClient, admin_token_tenant_b: str, popup_tenant_a: Popups
) -> None:
    """Same answer as GET /popups/{id} for the same caller and id."""
    popup_resp = client.get(
        f"/api/v1/popups/{popup_tenant_a.id}", headers=_bearer(admin_token_tenant_b)
    )
    resp = client.get(
        f"/api/v1/popups/{popup_tenant_a.id}/attendee-categories",
        headers=_bearer(admin_token_tenant_b),
    )
    assert popup_resp.status_code == resp.status_code == 404, resp.text


def test_backoffice_list_categories_unknown_popup_is_404(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    resp = client.get(
        f"/api/v1/popups/{uuid.uuid4()}/attendee-categories",
        headers=_bearer(admin_token_tenant_a),
    )
    assert resp.status_code == 404, resp.text


def test_backoffice_list_categories_own_popup_still_200(
    client: TestClient, admin_token_tenant_a: str, popup_tenant_a: Popups
) -> None:
    resp = client.get(
        f"/api/v1/popups/{popup_tenant_a.id}/attendee-categories",
        headers=_bearer(admin_token_tenant_a),
    )
    assert resp.status_code == 200, resp.text


def test_backoffice_sales_flow_categories_foreign_flow_is_404(
    client: TestClient,
    admin_token_tenant_b: str,
    default_flow_tenant_a,  # noqa: ANN001
) -> None:
    flow_id = default_flow_tenant_a.id
    get_resp = client.get(
        f"/api/v1/sales-flows/{flow_id}/attendee-categories",
        headers=_bearer(admin_token_tenant_b),
    )
    post_resp = client.post(
        f"/api/v1/sales-flows/{flow_id}/attendee-categories",
        headers=_bearer(admin_token_tenant_b),
        json={
            "popup_id": str(default_flow_tenant_a.popup_id),
            "key": f"x_{uuid.uuid4().hex[:6]}",
            "required_fields": [],
            "display_meta": {},
        },
    )
    assert get_resp.status_code == 404, get_resp.text
    assert post_resp.status_code == 404, post_resp.text


# --- Portal -----------------------------------------------------------------


def test_portal_list_categories_foreign_popup_is_404(
    client: TestClient, human_token_tenant_b: str, popup_tenant_a: Popups
) -> None:
    resp = client.get(
        f"/api/v1/portal/popups/{popup_tenant_a.id}/attendee-categories",
        headers=_bearer(human_token_tenant_b),
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Popup not found"


def test_portal_list_categories_own_popup_still_200(
    client: TestClient, human_token_tenant_b: str, popup_tenant_b: Popups
) -> None:
    resp = client.get(
        f"/api/v1/portal/popups/{popup_tenant_b.id}/attendee-categories",
        headers=_bearer(human_token_tenant_b),
    )
    assert resp.status_code == 200, resp.text


def test_portal_popup_tags_foreign_popup_is_404(
    client: TestClient, human_token_tenant_b: str, popup_tenant_a: Popups
) -> None:
    resp = client.get(
        f"/api/v1/events/portal/popup-tags/{popup_tenant_a.id}",
        headers=_bearer(human_token_tenant_b),
    )
    assert resp.status_code == 404, resp.text


def test_portal_popup_tags_own_popup_still_200(
    client: TestClient, human_token_tenant_b: str, popup_tenant_b: Popups
) -> None:
    resp = client.get(
        f"/api/v1/events/portal/popup-tags/{popup_tenant_b.id}",
        headers=_bearer(human_token_tenant_b),
    )
    assert resp.status_code == 200, resp.text
