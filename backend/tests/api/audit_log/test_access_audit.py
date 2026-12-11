"""Audit entries for staff users, API keys and other credentials.

Every mutation must write exactly one audit_logs row in the affected tenant,
and no row may carry a secret (raw key, key hash, login code, DB password).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.api_key.models import ApiKeys
from app.api.audit_log.models import AuditLog
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.publishable_key.models import PopupPublishableKeys
from app.api.tenant.models import Tenants
from app.api.third_party_app.models import ThirdPartyApps
from app.api.user.models import Users
from app.core.security import create_access_token
from tests._flow_helpers import application_flow_id

API = "/api/v1"


def _auth(token: str, tenant_id: uuid.UUID | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id is not None:
        headers["X-Tenant-Id"] = str(tenant_id)
    return headers


def _logs(db: Session, entity_id: uuid.UUID) -> list[AuditLog]:
    db.expire_all()
    return list(
        db.exec(
            select(AuditLog)
            .where(AuditLog.entity_id == entity_id)
            .order_by(AuditLog.created_at)
        ).all()
    )


def _only_log(db: Session, entity_id: uuid.UUID, action: str) -> AuditLog:
    logs = [log for log in _logs(db, entity_id) if log.action == action]
    assert len(logs) == 1, [log.action for log in _logs(db, entity_id)]
    return logs[0]


def _assert_no_secrets(log: AuditLog, *secrets: str | None) -> None:
    dumped = json.dumps(log.model_dump(mode="json"))
    for secret in secrets:
        if secret:
            assert secret not in dumped
    for forbidden in ("key_hash", "raw_key", "auth_code", "password"):
        assert forbidden not in dumped


def _expiry() -> str:
    return (datetime.now(UTC) + timedelta(days=7)).isoformat()


# ---------------------------------------------------------------------------
# Backoffice users
# ---------------------------------------------------------------------------


def test_user_lifecycle_is_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_user_tenant_a: Users,
    admin_token_tenant_a: str,
) -> None:
    headers = _auth(admin_token_tenant_a)
    email = f"audited-{uuid.uuid4().hex[:8]}@test.com"

    created = client.post(
        f"{API}/users",
        headers=headers,
        json={"email": email, "role": "viewer", "full_name": "Audited"},
    )
    assert created.status_code == 201, created.text
    user_id = uuid.UUID(created.json()["id"])

    log = _only_log(db, user_id, "user.created")
    assert log.tenant_id == tenant_a.id
    assert log.entity_type == "user"
    assert log.entity_label == email
    assert log.actor_type == "user"
    assert log.actor_id == admin_user_tenant_a.id
    assert log.source == "backoffice"
    assert log.details == {
        "snapshot": {
            "email": email,
            "full_name": "Audited",
            "role": "viewer",
            "tenant_id": str(tenant_a.id),
        }
    }
    _assert_no_secrets(log)

    # Role change: exactly one entry, with old and new role.
    role = client.patch(
        f"{API}/users/{user_id}", headers=headers, json={"role": "operator"}
    )
    assert role.status_code == 200, role.text
    log = _only_log(db, user_id, "user.role_changed")
    assert log.details["changes"] == {"role": {"old": "viewer", "new": "operator"}}
    assert log.details["snapshot"]["role"] == "operator"

    # Email change is a plain update.
    new_email = f"renamed-{uuid.uuid4().hex[:8]}@test.com"
    renamed = client.patch(
        f"{API}/users/{user_id}", headers=headers, json={"email": new_email}
    )
    assert renamed.status_code == 200, renamed.text
    log = _only_log(db, user_id, "user.updated")
    assert log.details["changes"] == {"email": {"old": email, "new": new_email}}
    assert log.entity_label == new_email

    # A PATCH that changes nothing records nothing.
    before = len(_logs(db, user_id))
    noop = client.patch(
        f"{API}/users/{user_id}", headers=headers, json={"role": "operator"}
    )
    assert noop.status_code == 200
    assert len(_logs(db, user_id)) == before

    deleted = client.delete(f"{API}/users/{user_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    log = _only_log(db, user_id, "user.deleted")
    assert log.details["snapshot"]["role"] == "operator"
    assert [entry.action for entry in _logs(db, user_id)] == [
        "user.created",
        "user.role_changed",
        "user.updated",
        "user.deleted",
    ]
    for entry in _logs(db, user_id):
        _assert_no_secrets(entry)


def test_superadmin_user_change_is_logged_in_affected_tenant(
    client: TestClient,
    db: Session,
    tenant_b: Tenants,
    superadmin_user: Users,
    superadmin_token: str,
) -> None:
    email = f"sa-made-{uuid.uuid4().hex[:8]}@test.com"
    created = client.post(
        f"{API}/users",
        headers=_auth(superadmin_token),
        json={"email": email, "role": "admin", "tenant_id": str(tenant_b.id)},
    )
    assert created.status_code == 201, created.text
    user_id = uuid.UUID(created.json()["id"])

    log = _only_log(db, user_id, "user.created")
    assert log.tenant_id == tenant_b.id
    assert log.actor_id == superadmin_user.id


def test_rejected_user_change_writes_no_log(
    client: TestClient,
    db: Session,
    viewer_user_tenant_a: Users,
    operator_token_tenant_a: str,
) -> None:
    # An operator cannot promote anyone to admin.
    response = client.patch(
        f"{API}/users/{viewer_user_tenant_a.id}",
        headers=_auth(operator_token_tenant_a),
        json={"role": "admin"},
    )
    assert response.status_code == 403
    assert not [
        log
        for log in _logs(db, viewer_user_tenant_a.id)
        if log.action == "user.role_changed"
        and log.details["changes"]["role"]["new"] == "admin"
    ]


# ---------------------------------------------------------------------------
# Backoffice (admin) API keys
# ---------------------------------------------------------------------------


def test_admin_api_key_create_and_revoke_are_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_user_tenant_a: Users,
    admin_token_tenant_a: str,
) -> None:
    headers = _auth(admin_token_tenant_a)
    expires_at = _expiry()
    created = client.post(
        f"{API}/backoffice/api-keys",
        headers=headers,
        json={
            "name": "Audited key",
            "scopes": ["events:read", "events:write"],
            "expires_at": expires_at,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    key_id = uuid.UUID(body["id"])
    raw_key = body["raw_key"]
    key_hash = db.get(ApiKeys, key_id).key_hash

    log = _only_log(db, key_id, "admin_api_key.created")
    assert log.tenant_id == tenant_a.id
    assert log.entity_type == "admin_api_key"
    assert log.entity_label == "Audited key"
    assert log.actor_id == admin_user_tenant_a.id
    assert log.details["name"] == "Audited key"
    assert log.details["prefix"] == body["prefix"]
    assert log.details["scopes"] == ["events:read", "events:write"]
    assert log.details["expires_at"] is not None
    assert log.details["owner_user_id"] == str(admin_user_tenant_a.id)
    _assert_no_secrets(log, raw_key, key_hash)

    revoked = client.delete(f"{API}/backoffice/api-keys/{key_id}", headers=headers)
    assert revoked.status_code == 204, revoked.text
    log = _only_log(db, key_id, "admin_api_key.revoked")
    _assert_no_secrets(log, raw_key, key_hash)

    # Revoking again is idempotent and does not log twice.
    again = client.delete(f"{API}/backoffice/api-keys/{key_id}", headers=headers)
    assert again.status_code == 204
    assert len(_logs(db, key_id)) == 2


def test_superadmin_admin_api_key_is_logged_in_target_tenant(
    client: TestClient,
    db: Session,
    tenant_b: Tenants,
    superadmin_token: str,
) -> None:
    created = client.post(
        f"{API}/backoffice/api-keys",
        headers=_auth(superadmin_token, tenant_b.id),
        json={"name": "SA key", "scopes": ["events:read"]},
    )
    assert created.status_code == 201, created.text
    key_id = uuid.UUID(created.json()["id"])
    assert _only_log(db, key_id, "admin_api_key.created").tenant_id == tenant_b.id


# ---------------------------------------------------------------------------
# Human (portal) API keys
# ---------------------------------------------------------------------------


def _member(db: Session, tenant: Tenants) -> tuple[Humans, Popups]:
    from app.api.application.models import Applications
    from app.api.application.schemas import ApplicationStatus

    human = Humans(
        tenant_id=tenant.id,
        email=f"ak-audit-{uuid.uuid4().hex[:8]}@test.com",
        first_name="Key",
        last_name="Owner",
    )
    popup = Popups(
        name=f"Audit Popup {uuid.uuid4().hex[:6]}",
        slug=f"audit-{uuid.uuid4().hex[:10]}",
        tenant_id=tenant.id,
    )
    db.add(human)
    db.add(popup)
    db.commit()
    db.refresh(human)
    db.refresh(popup)
    db.add(
        Applications(
            sales_flow_id=application_flow_id(db, popup.id),
            tenant_id=tenant.id,
            popup_id=popup.id,
            human_id=human.id,
            status=ApplicationStatus.ACCEPTED.value,
        )
    )
    db.commit()
    return human, popup


def test_human_api_key_create_and_revoke_are_audited(
    client: TestClient, db: Session, tenant_a: Tenants
) -> None:
    human, popup = _member(db, tenant_a)
    headers = _auth(create_access_token(subject=human.id, token_type="human"))

    created = client.post(
        f"{API}/api-keys",
        headers=headers,
        json={
            "name": "Portal key",
            "scopes": ["events:read"],
            "popup_id": str(popup.id),
            "expires_at": _expiry(),
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    key_id = uuid.UUID(body["id"])
    raw_key = body["key"]
    key_hash = db.get(ApiKeys, key_id).key_hash

    log = _only_log(db, key_id, "api_key.created")
    assert log.tenant_id == tenant_a.id
    assert log.popup_id == popup.id
    assert log.entity_type == "api_key"
    assert log.actor_type == "human"
    assert log.actor_id == human.id
    assert log.source == "portal"
    assert log.details["scopes"] == ["events:read"]
    assert log.details["owner_human_id"] == str(human.id)
    _assert_no_secrets(log, raw_key, key_hash)

    revoked = client.delete(f"{API}/api-keys/{key_id}", headers=headers)
    assert revoked.status_code == 204, revoked.text
    _assert_no_secrets(_only_log(db, key_id, "api_key.revoked"), raw_key, key_hash)


def test_admin_bulk_revoke_of_human_keys_is_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_user_tenant_a: Users,
    admin_token_tenant_a: str,
) -> None:
    from app.api.api_key import crud as api_key_crud

    human, popup = _member(db, tenant_a)
    raws = []
    for name in ("one", "two"):
        _row, raw = api_key_crud.create_for_human(
            db,
            tenant_id=tenant_a.id,
            human_id=human.id,
            popup_id=popup.id,
            name=name,
            expires_at=None,
            scopes=["events:read"],
        )
        raws.append(raw)

    response = client.post(
        f"{API}/humans/{human.id}/api-keys/revoke",
        headers=_auth(admin_token_tenant_a),
    )
    assert response.status_code == 204, response.text

    log = _only_log(db, human.id, "api_key.bulk_revoked")
    assert log.tenant_id == tenant_a.id
    assert log.entity_type == "human"
    assert log.actor_id == admin_user_tenant_a.id
    assert log.details["count"] == 2
    assert log.details["reason"] == "admin_revoke"
    assert sorted(k["name"] for k in log.details["keys"]) == ["one", "two"]
    _assert_no_secrets(log, *raws)

    # Nothing left to revoke: no further entry.
    again = client.post(
        f"{API}/humans/{human.id}/api-keys/revoke",
        headers=_auth(admin_token_tenant_a),
    )
    assert again.status_code == 204
    assert len(_logs(db, human.id)) == 1


# ---------------------------------------------------------------------------
# Publishable keys and third-party apps
# ---------------------------------------------------------------------------


def test_publishable_key_create_and_revoke_are_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_token_tenant_a: str,
) -> None:
    headers = _auth(admin_token_tenant_a)
    created = client.post(
        f"{API}/publishable-keys",
        headers=headers,
        json={"name": "Checkout", "allowed_origins": ["https://shop.example.com"]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    key_id = uuid.UUID(body["id"])
    key_hash = db.get(PopupPublishableKeys, key_id).key_hash

    log = _only_log(db, key_id, "publishable_key.created")
    assert log.tenant_id == tenant_a.id
    assert log.details == {
        "name": "Checkout",
        "prefix": body["key_prefix"],
        "allowed_origins": ["https://shop.example.com"],
    }
    _assert_no_secrets(log, body["key"], key_hash)

    revoked = client.delete(f"{API}/publishable-keys/{key_id}", headers=headers)
    assert revoked.status_code == 204, revoked.text
    _assert_no_secrets(
        _only_log(db, key_id, "publishable_key.revoked"), body["key"], key_hash
    )


def test_third_party_app_lifecycle_is_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_token_tenant_a: str,
) -> None:
    headers = _auth(admin_token_tenant_a)
    name = f"audit-app-{uuid.uuid4().hex[:6]}"
    created = client.post(
        f"{API}/third-party-apps",
        headers=headers,
        json={
            "name": name,
            "allowed_token_scopes": ["portal:applications:read"],
            "allowed_api_key_scopes": ["events:read"],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    app_id = uuid.UUID(body["id"])
    first_key = body["raw_key"]
    first_hash = db.get(ThirdPartyApps, app_id).key_hash

    log = _only_log(db, app_id, "third_party_app.created")
    assert log.tenant_id == tenant_a.id
    assert log.details["snapshot"]["allowed_api_key_scopes"] == ["events:read"]
    _assert_no_secrets(log, first_key, first_hash)

    updated = client.patch(
        f"{API}/third-party-apps/{app_id}",
        headers=headers,
        json={"allowed_api_key_scopes": ["events:read", "rsvp:write"]},
    )
    assert updated.status_code == 200, updated.text
    log = _only_log(db, app_id, "third_party_app.updated")
    assert log.details["changes"] == {
        "allowed_api_key_scopes": {
            "old": ["events:read"],
            "new": ["events:read", "rsvp:write"],
        }
    }

    rotated = client.post(f"{API}/third-party-apps/{app_id}/rotate", headers=headers)
    assert rotated.status_code == 200, rotated.text
    second_key = rotated.json()["raw_key"]
    second_hash = db.get(ThirdPartyApps, app_id).key_hash
    _assert_no_secrets(
        _only_log(db, app_id, "third_party_app.key_rotated"),
        first_key,
        second_key,
        first_hash,
        second_hash,
    )

    revoked = client.delete(f"{API}/third-party-apps/{app_id}", headers=headers)
    assert revoked.status_code == 204, revoked.text
    _only_log(db, app_id, "third_party_app.revoked")
    assert len(_logs(db, app_id)) == 4
    for entry in _logs(db, app_id):
        _assert_no_secrets(entry, first_key, second_key, first_hash, second_hash)


# ---------------------------------------------------------------------------
# Tenant database credentials
# ---------------------------------------------------------------------------


def test_viewing_tenant_db_credentials_is_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_user_tenant_a: Users,
    admin_token_tenant_a: str,
) -> None:
    response = client.get(
        f"{API}/tenants/{tenant_a.id}/credentials",
        headers=_auth(admin_token_tenant_a),
    )
    assert response.status_code == 200, response.text
    password = response.json()["credentials"][0]["db_password"]

    logs = [
        log
        for log in _logs(db, tenant_a.id)
        if log.action == "tenant_credentials.viewed"
        and log.actor_id == admin_user_tenant_a.id
    ]
    log = logs[-1]
    assert log.tenant_id == tenant_a.id
    assert log.entity_type == "tenant"
    assert log.details == {"credential_types": ["readonly"]}
    _assert_no_secrets(log, password)


def test_revoking_tenant_db_credentials_is_audited(
    client: TestClient,
    db: Session,
    superadmin_user: Users,
    superadmin_token: str,
) -> None:
    from app.core.tenant_db import ensure_tenant_credentials

    tenant = Tenants(name="Cred audit", slug=f"cred-audit-{uuid.uuid4().hex[:8]}")
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    ensure_tenant_credentials(db, tenant.id)

    response = client.delete(
        f"{API}/tenants/{tenant.id}/credentials", headers=_auth(superadmin_token)
    )
    assert response.status_code == 204, response.text

    log = _only_log(db, tenant.id, "tenant_credentials.revoked")
    assert log.tenant_id == tenant.id
    assert log.actor_id == superadmin_user.id
    assert log.details == {"credential_types": ["crud", "readonly"]}
    _assert_no_secrets(log)


def test_red_flag_bulk_revoke_is_audited(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    admin_token_tenant_a: str,
) -> None:
    from app.api.api_key import crud as api_key_crud

    human, popup = _member(db, tenant_a)
    api_key_crud.create_for_human(
        db,
        tenant_id=tenant_a.id,
        human_id=human.id,
        popup_id=popup.id,
        name="flagged",
        expires_at=None,
        scopes=["events:read"],
    )
    response = client.patch(
        f"{API}/humans/{human.id}",
        headers=_auth(admin_token_tenant_a),
        json={"rating": "red_flag"},
    )
    assert response.status_code == 200, response.text
    log = _only_log(db, human.id, "api_key.bulk_revoked")
    assert log.details["reason"] == "red_flag"
    assert log.details["count"] == 1
    assert (
        db.exec(
            select(ApiKeys).where(
                ApiKeys.human_id == human.id, ApiKeys.revoked_at.is_(None)
            )
        ).first()
        is None
    )
