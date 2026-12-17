"""Saving a SimpleFI API key stores the merchant account it belongs to.

SimpleFI answers which merchant a key belongs to and which public key signs
that merchant's notifications. The backoffice shows the merchant's name; the
public key is what webhook signatures are checked against.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.popup.models import Popups
from tests._flow_helpers import application_flow_id
from tests._simplefi import (
    TEST_SIMPLEFI_API_KEY,
    TEST_SIMPLEFI_MERCHANT_ID,
    TEST_SIMPLEFI_MERCHANT_NAME,
    TEST_SIMPLEFI_WEBHOOK_PUBLIC_KEY,
    FakeSimpleFI,
    simplefi_test_api_key,
)

# A well-formed key for a merchant SimpleFI does not know: answered with 401.
UNKNOWN_KEY = simplefi_test_api_key("6a00000000000000000000ff")
MERCHANT_CALLS = "/merchants/me"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_popup(client: TestClient, token: str, **fields) -> dict:
    response = client.post(
        "/api/v1/popups",
        headers=_headers(token),
        json={"name": f"SimpleFI account {uuid.uuid4().hex[:8]}", **fields},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _assert_account(body: dict) -> None:
    assert body["simplefi_merchant_id"] == TEST_SIMPLEFI_MERCHANT_ID
    assert body["simplefi_merchant_name"] == TEST_SIMPLEFI_MERCHANT_NAME
    assert body["simplefi_webhook_public_key"] == TEST_SIMPLEFI_WEBHOOK_PUBLIC_KEY


def _assert_no_account(body: dict) -> None:
    assert body["simplefi_merchant_id"] is None
    assert body["simplefi_merchant_name"] is None
    assert body["simplefi_webhook_public_key"] is None


# ---------------------------------------------------------------------------
# Lookup before saving
# ---------------------------------------------------------------------------


def test_lookup_names_the_merchant_behind_a_key(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    response = client.post(
        "/api/v1/simplefi/account-lookup",
        headers=_headers(admin_token_tenant_a),
        json={"api_key": TEST_SIMPLEFI_API_KEY},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "merchant_id": TEST_SIMPLEFI_MERCHANT_ID,
        "merchant_name": TEST_SIMPLEFI_MERCHANT_NAME,
        "webhook_public_key": TEST_SIMPLEFI_WEBHOOK_PUBLIC_KEY,
    }


def test_lookup_rejects_a_key_simplefi_does_not_accept(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    response = client.post(
        "/api/v1/simplefi/account-lookup",
        headers=_headers(admin_token_tenant_a),
        json={"api_key": UNKNOWN_KEY},
    )

    assert response.status_code == 422, response.text
    assert UNKNOWN_KEY not in response.text


def test_lookup_reports_simplefi_being_down_as_503(
    client: TestClient, admin_token_tenant_a: str, simplefi: FakeSimpleFI
) -> None:
    simplefi.fail_next("GET", MERCHANT_CALLS, status_code=502)

    response = client.post(
        "/api/v1/simplefi/account-lookup",
        headers=_headers(admin_token_tenant_a),
        json={"api_key": TEST_SIMPLEFI_API_KEY},
    )

    assert response.status_code == 503, response.text


def test_lookup_needs_write_access(
    client: TestClient, viewer_token_tenant_a: str
) -> None:
    response = client.post(
        "/api/v1/simplefi/account-lookup",
        headers=_headers(viewer_token_tenant_a),
        json={"api_key": TEST_SIMPLEFI_API_KEY},
    )

    assert response.status_code == 403, response.text


# ---------------------------------------------------------------------------
# Popups
# ---------------------------------------------------------------------------


def test_creating_a_popup_with_a_key_stores_its_account(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    popup = _create_popup(
        client, admin_token_tenant_a, simplefi_api_key=TEST_SIMPLEFI_API_KEY
    )

    _assert_account(popup)


def test_a_popup_is_not_created_with_a_rejected_key(
    client: TestClient, admin_token_tenant_a: str, db: Session
) -> None:
    slug = f"rejected-key-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/v1/popups",
        headers=_headers(admin_token_tenant_a),
        json={"name": slug, "slug": slug, "simplefi_api_key": UNKNOWN_KEY},
    )

    assert response.status_code == 422, response.text
    assert db.exec(select(Popups).where(Popups.slug == slug)).first() is None


def test_changing_and_clearing_the_key_follows_the_account(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    popup = _create_popup(client, admin_token_tenant_a)
    _assert_no_account(popup)
    url = f"/api/v1/popups/{popup['id']}"

    added = client.patch(
        url,
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": TEST_SIMPLEFI_API_KEY},
    )
    assert added.status_code == 200, added.text
    _assert_account(added.json())

    cleared = client.patch(
        url, headers=_headers(admin_token_tenant_a), json={"simplefi_api_key": None}
    )
    assert cleared.status_code == 200, cleared.text
    _assert_no_account(cleared.json())


def test_a_rejected_key_leaves_the_popup_as_it_was(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    popup = _create_popup(
        client, admin_token_tenant_a, simplefi_api_key=TEST_SIMPLEFI_API_KEY
    )

    response = client.patch(
        f"/api/v1/popups/{popup['id']}",
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": UNKNOWN_KEY, "tagline": "changed"},
    )

    assert response.status_code == 422, response.text
    stored = client.get(
        f"/api/v1/popups/{popup['id']}", headers=_headers(admin_token_tenant_a)
    ).json()
    assert stored["simplefi_api_key"] == TEST_SIMPLEFI_API_KEY
    assert stored["tagline"] != "changed"
    _assert_account(stored)


def test_saving_with_the_same_key_does_not_ask_simplefi_again(
    client: TestClient, admin_token_tenant_a: str, simplefi: FakeSimpleFI
) -> None:
    popup = _create_popup(
        client, admin_token_tenant_a, simplefi_api_key=TEST_SIMPLEFI_API_KEY
    )
    calls_before = len(simplefi.calls("GET", MERCHANT_CALLS))

    response = client.patch(
        f"/api/v1/popups/{popup['id']}",
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": TEST_SIMPLEFI_API_KEY, "tagline": "same key"},
    )

    assert response.status_code == 200, response.text
    assert len(simplefi.calls("GET", MERCHANT_CALLS)) == calls_before


def _legacy_popup(client: TestClient, token: str, db: Session) -> str:
    """A popup whose key was saved before accounts were looked up."""
    popup_id = _create_popup(client, token)["id"]
    row = db.get(Popups, uuid.UUID(popup_id))
    assert row is not None
    row.simplefi_api_key = TEST_SIMPLEFI_API_KEY
    db.add(row)
    db.commit()
    return popup_id


def test_any_save_fills_in_the_account_of_an_older_key(
    client: TestClient, admin_token_tenant_a: str, db: Session
) -> None:
    popup_id = _legacy_popup(client, admin_token_tenant_a, db)

    response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_headers(admin_token_tenant_a),
        json={"tagline": "unrelated"},
    )

    assert response.status_code == 200, response.text
    _assert_account(response.json())


def test_simplefi_being_down_does_not_block_saving_an_older_key(
    client: TestClient,
    admin_token_tenant_a: str,
    db: Session,
    simplefi: FakeSimpleFI,
) -> None:
    popup_id = _legacy_popup(client, admin_token_tenant_a, db)
    simplefi.fail_next("GET", MERCHANT_CALLS, status_code=503)

    response = client.patch(
        f"/api/v1/popups/{popup_id}",
        headers=_headers(admin_token_tenant_a),
        json={"tagline": "saved anyway"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["tagline"] == "saved anyway"
    _assert_no_account(response.json())


# ---------------------------------------------------------------------------
# Sales flows
# ---------------------------------------------------------------------------


@pytest.fixture
def flow_url(client: TestClient, admin_token_tenant_a: str, db: Session) -> str:
    popup = _create_popup(client, admin_token_tenant_a)
    flow_id = application_flow_id(db, uuid.UUID(popup["id"]))
    return f"/api/v1/sales-flows/{flow_id}"


def test_a_flow_with_its_own_key_stores_its_account(
    client: TestClient, admin_token_tenant_a: str, flow_url: str
) -> None:
    response = client.patch(
        flow_url,
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": TEST_SIMPLEFI_API_KEY},
    )

    assert response.status_code == 200, response.text
    _assert_account(response.json())

    # Saving other settings leaves the account in place.
    other = client.patch(
        flow_url, headers=_headers(admin_token_tenant_a), json={"name": "Renamed"}
    )
    assert other.status_code == 200, other.text
    _assert_account(other.json())

    cleared = client.patch(
        flow_url,
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": None},
    )
    assert cleared.status_code == 200, cleared.text
    _assert_no_account(cleared.json())


def test_a_flow_rejects_a_key_simplefi_does_not_accept(
    client: TestClient, admin_token_tenant_a: str, flow_url: str
) -> None:
    response = client.patch(
        flow_url,
        headers=_headers(admin_token_tenant_a),
        json={"simplefi_api_key": UNKNOWN_KEY},
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"].startswith("SimpleFi rejected this API key")


def test_creating_a_flow_with_a_key_stores_its_account(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    popup = _create_popup(client, admin_token_tenant_a)
    response = client.post(
        "/api/v1/sales-flows",
        headers=_headers(admin_token_tenant_a),
        json={
            "popup_id": popup["id"],
            "slug": f"own-account-{uuid.uuid4().hex[:6]}",
            "name": "Own account",
            "type": "direct",
            "simplefi_api_key": TEST_SIMPLEFI_API_KEY,
        },
    )

    assert response.status_code == 201, response.text
    _assert_account(response.json())
