import hmac
import json
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
from sqlmodel import select

from app.api.audit_log.models import AuditLog
from app.api.outbound_webhook.models import OutboundWebhook
from app.core.config import Environment, settings
from app.services import outbound_webhooks
from app.utils.encryption import decrypt
from tests.api.payment.test_pending_release_return import _make_popup

BASE = "/api/v1/outbound-webhooks"
SECRET_URL = "http://127.0.0.1:8089/private-path?token=private-token"


def _auth(token, tenant_id=None):
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id is not None:
        headers["X-Tenant-Id"] = str(tenant_id)
    return headers


def _body(**overrides):
    return {
        "name": "Sales",
        "url": SECRET_URL,
        "event_types": ["payment.approved"],
        "enabled": False,
        **overrides,
    }


def test_webhook_crud_permissions_and_test_send(
    client,
    db,
    test_engine,
    tenant_a,
    tenant_b,
    admin_token_tenant_a,
    admin_token_tenant_b,
    viewer_token_tenant_a,
    operator_token_tenant_a,
    superadmin_token,
    monkeypatch,
):
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.DEV)
    monkeypatch.setattr(outbound_webhooks, "engine", test_engine)
    popup = _make_popup(db, tenant_a, slug_prefix="webhook", commit=True)
    foreign_popup = _make_popup(
        db, tenant_b, slug_prefix="webhook-foreign", commit=True
    )
    admin = _auth(admin_token_tenant_a)
    other = _auth(admin_token_tenant_b, tenant_a.id)
    superadmin = _auth(superadmin_token, tenant_a.id)

    assert (
        client.post(
            BASE, headers=admin, json=_body(popup_id=str(foreign_popup.id))
        ).status_code
        == 404
    )
    response = client.post(BASE, headers=admin, json=_body(popup_id=str(popup.id)))
    assert response.status_code == 201, response.text
    created = response.json()
    secret = created.pop("signing_secret")
    assert len(secret) >= 32
    assert created["url_display"] == "http://127.0.0.1:8089/…"
    assert created["popup_name"] == popup.name
    assert created["last_delivery_at"] is None
    assert set(created) == {
        "id",
        "popup_id",
        "popup_name",
        "name",
        "url_display",
        "event_types",
        "enabled",
        "created_at",
        "updated_at",
        "last_delivery_at",
        "last_delivery_status",
    }
    webhook_id = UUID(created["id"])
    path = f"{BASE}/{webhook_id}"
    row = db.get(OutboundWebhook, webhook_id)
    assert decrypt(row.url_encrypted) == SECRET_URL != row.url_encrypted
    assert (
        decrypt(row.signing_secret_encrypted) == secret != row.signing_secret_encrypted
    )

    for headers, expected in (
        (_auth(viewer_token_tenant_a), 403),
        (_auth(operator_token_tenant_a), 403),
        (other, 404),
    ):
        for method, endpoint, kwargs in (
            ("PATCH", path, {"json": {"url": SECRET_URL}}),
            ("DELETE", path, {}),
            ("POST", path + "/test", {}),
            ("POST", path + "/rotate-secret", {}),
        ):
            assert (
                client.request(method, endpoint, headers=headers, **kwargs).status_code
                == expected
            )
        if expected == 403:
            assert client.get(BASE, headers=headers).status_code == 403
            assert client.post(BASE, headers=headers, json=_body()).status_code == 403
    assert client.get(BASE, headers=other).json() == []
    assert client.get(BASE, headers=_auth(superadmin_token)).status_code == 400
    assert client.get(BASE, headers=superadmin).json() == [created]
    assert client.get(BASE, headers=admin).json() == [created]

    for invalid in (
        {"name": None},
        {"url": {"would_leak": SECRET_URL}},
        {"event_types": []},
    ):
        response = client.patch(path, headers=admin, json=invalid)
        assert response.status_code == 422
        assert "private-token" not in response.text
    response = client.post(BASE, headers=admin, json=_body(name=None))
    assert response.status_code == 422
    assert "private-token" not in response.text
    assert (
        client.patch(
            path, headers=admin, json={"popup_id": str(foreign_popup.id)}
        ).status_code
        == 404
    )

    patch = client.patch(
        path, headers=superadmin, json={"name": "All sales", "popup_id": None}
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["name"] == "All sales"
    assert patch.json()["popup_id"] is None
    assert patch.json()["popup_name"] is None
    assert set(patch.json()) == set(created)
    db.refresh(row)
    assert decrypt(row.url_encrypted) == SECRET_URL

    replacement = "http://127.0.0.1:8090/replacement-token"
    response = client.patch(path, headers=admin, json={"url": replacement})
    assert response.status_code == 200, response.text
    assert response.json()["url_display"] == "http://127.0.0.1:8090/…"
    assert "replacement-token" not in response.text
    db.refresh(row)
    assert decrypt(row.url_encrypted) == replacement

    rotated = client.post(path + "/rotate-secret", headers=admin)
    assert rotated.status_code == 200
    new_secret = rotated.json()["signing_secret"]
    assert len(new_secret) >= 32 and new_secret != secret
    assert set(rotated.json()) == {"signing_secret"}
    db.refresh(row)
    assert decrypt(row.signing_secret_encrypted) == new_secret

    post = Mock(return_value=httpx.Response(204))
    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda **_: httpx.MockTransport(post)
    )
    response = client.post(path + "/test", headers=admin)
    assert response.json() == {"status_code": 204, "ok": True, "error": None}
    post.assert_called_once()
    request = post.call_args.args[0]
    assert str(request.url) == replacement
    body = json.loads(request.content)
    assert body["test"] is True
    assert body["text"].startswith("*TEST* · ")
    timestamp, signature = request.headers["x-edgeos-signature"].split(",")
    assert (
        signature
        == "v1="
        + hmac.digest(
            new_secret.encode(),
            timestamp[2:].encode() + b"." + request.content,
            "sha256",
        ).hex()
    )
    listing = client.get(BASE, headers=admin).json()[0]
    # TEST sends never overwrite the last live delivery outcome.
    assert listing["last_delivery_status"] is None
    assert listing["last_delivery_at"] is None
    assert "signing_secret" not in listing

    assert client.delete(path, headers=admin).status_code == 204
    assert client.delete(path, headers=admin).status_code == 404
    assert client.get(BASE, headers=admin).json() == []
    entries = db.exec(select(AuditLog).where(AuditLog.entity_id == webhook_id)).all()
    assert sorted(entry.action for entry in entries) == [
        "outbound_webhook.created",
        "outbound_webhook.deleted",
        "outbound_webhook.secret_rotated",
        "outbound_webhook.updated",
        "outbound_webhook.updated",
    ]
    assert all(
        entry.details is None and entry.entity_label is None for entry in entries
    )


def test_private_urls_are_rejected_on_create_and_update(
    client, admin_token_tenant_a, monkeypatch
):
    headers = _auth(admin_token_tenant_a)
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.DEV)
    created = client.post(BASE, headers=headers, json=_body(name=str(uuid4())))
    assert created.status_code == 201
    path = f"{BASE}/{created.json()['id']}"
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", False)
    for response in (
        client.post(
            BASE, headers=headers, json=_body(url="https://127.0.0.1/private-path")
        ),
        client.patch(path, headers=headers, json={"url": "https://[::1]/private-path"}),
    ):
        assert response.status_code == 422
        assert "private-path" not in response.text
    assert client.delete(path, headers=headers).status_code == 204
