"""Audit entries for access changes: staff users, API keys and other credentials.

Every helper here builds `details` from an explicit allowlist of fields, so a
secret can never reach the audit log by accident: no raw key, no key hash, no
login code, no database password. Helpers only stage the row (no commit); the
caller commits it together with the change it describes.

Entries always go to the tenant that owns the affected row, so a superadmin
acting on another organization is logged in that organization.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlmodel import Session

from app.api.audit_log.actor import AuditActor
from app.api.audit_log.constants import AuditAction, AuditEntityType
from app.api.audit_log.crud import audit_logs_crud
from app.api.audit_log.snapshot import compute_changes, jsonable

if TYPE_CHECKING:
    from app.api.api_key.models import ApiKeys
    from app.api.publishable_key.models import PopupPublishableKeys
    from app.api.third_party_app.models import ThirdPartyApps
    from app.api.user.models import Users

# Staff-user fields worth auditing. Login codes and attempt counters are
# deliberately left out.
USER_AUDIT_FIELDS = ("email", "full_name", "role", "tenant_id")

THIRD_PARTY_APP_AUDIT_FIELDS = (
    "name",
    "prefix",
    "allowed_token_scopes",
    "allowed_api_key_scopes",
    "sso_start_url",
    "sso_redirect_uri",
)


def _pick(obj: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: jsonable(getattr(obj, field, None)) for field in fields}


def user_snapshot(user: Users) -> dict[str, Any]:
    return _pick(user, USER_AUDIT_FIELDS)


def record_user_created(db: Session, *, actor: AuditActor, user: Users) -> bool:
    details = {"snapshot": user_snapshot(user)}
    return _record_user(db, actor, user, AuditAction.USER_CREATED, details)


def record_user_updated(
    db: Session, *, actor: AuditActor, user: Users, before: dict[str, Any]
) -> bool:
    """Record an effective change; returns False (nothing staged) for a no-op."""
    after = user_snapshot(user)
    changes = compute_changes(before, after)
    if not changes:
        return False
    action = (
        AuditAction.USER_ROLE_CHANGED if "role" in changes else AuditAction.USER_UPDATED
    )
    return _record_user(
        db, actor, user, action, {"snapshot": after, "changes": changes}
    )


def record_user_deleted(db: Session, *, actor: AuditActor, user: Users) -> bool:
    details = {"snapshot": user_snapshot(user)}
    return _record_user(db, actor, user, AuditAction.USER_DELETED, details)


def _record_user(
    db: Session,
    actor: AuditActor,
    user: Users,
    action: str,
    details: dict[str, Any],
) -> bool:
    # A superadmin account belongs to no organization, and audit_logs is
    # tenant-scoped, so there is no tenant to write its entry to.
    if user.tenant_id is None:
        return False
    audit_logs_crud.record(
        db,
        tenant_id=user.tenant_id,
        actor=actor,
        action=action,
        entity_type=AuditEntityType.USER,
        entity_id=user.id,
        entity_label=user.email,
        details=details,
    )
    return True


def api_key_details(row: ApiKeys) -> dict[str, Any]:
    details: dict[str, Any] = {
        "name": row.name,
        "prefix": row.prefix,
        "scopes": list(row.scopes or []),
        "expires_at": jsonable(row.expires_at),
    }
    if row.user_id is not None:
        details["owner_user_id"] = str(row.user_id)
    if row.human_id is not None:
        details["owner_human_id"] = str(row.human_id)
    return details


def record_api_key(
    db: Session,
    *,
    actor: AuditActor,
    row: ApiKeys,
    action: str,
    owner_label: str | None = None,
) -> None:
    """Record creation or revocation of a backoffice (admin) or human API key."""
    is_admin_key = row.user_id is not None
    details = api_key_details(row)
    if owner_label:
        details["owner"] = owner_label
    audit_logs_crud.record(
        db,
        tenant_id=row.tenant_id,
        actor=actor,
        action=action,
        entity_type=(
            AuditEntityType.ADMIN_API_KEY if is_admin_key else AuditEntityType.API_KEY
        ),
        entity_id=row.id,
        entity_label=row.name,
        popup_id=row.popup_id,
        details=details,
    )


def record_api_keys_bulk_revoked(
    db: Session,
    *,
    actor: AuditActor,
    tenant_id: uuid.UUID,
    human_id: uuid.UUID,
    human_label: str | None,
    rows: list[ApiKeys],
    reason: str,
) -> None:
    audit_logs_crud.record(
        db,
        tenant_id=tenant_id,
        actor=actor,
        action=AuditAction.API_KEYS_BULK_REVOKED,
        entity_type=AuditEntityType.HUMAN,
        entity_id=human_id,
        entity_label=human_label,
        details={
            "reason": reason,
            "count": len(rows),
            "keys": [
                {"id": str(row.id), "name": row.name, "prefix": row.prefix}
                for row in rows
            ],
        },
    )


def record_publishable_key(
    db: Session, *, actor: AuditActor, row: PopupPublishableKeys, action: str
) -> None:
    audit_logs_crud.record(
        db,
        tenant_id=row.tenant_id,
        actor=actor,
        action=action,
        entity_type=AuditEntityType.PUBLISHABLE_KEY,
        entity_id=row.id,
        entity_label=row.name,
        details={
            "name": row.name,
            "prefix": row.key_prefix,
            "allowed_origins": list(row.allowed_origins or []),
        },
    )


def third_party_app_snapshot(app: ThirdPartyApps) -> dict[str, Any]:
    return _pick(app, THIRD_PARTY_APP_AUDIT_FIELDS)


def record_third_party_app(
    db: Session,
    *,
    actor: AuditActor,
    app: ThirdPartyApps,
    action: str,
    before: dict[str, Any] | None = None,
) -> bool:
    """Record an app change; an update that changed nothing records nothing."""
    snapshot = third_party_app_snapshot(app)
    details: dict[str, Any] = {"snapshot": snapshot}
    if before is not None:
        changes = compute_changes(before, snapshot)
        if not changes:
            return False
        details["changes"] = changes
    audit_logs_crud.record(
        db,
        tenant_id=app.tenant_id,
        actor=actor,
        action=action,
        entity_type=AuditEntityType.THIRD_PARTY_APP,
        entity_id=app.id,
        entity_label=app.name,
        details=details,
    )
    return True


def record_tenant_credentials(
    db: Session,
    *,
    actor: AuditActor,
    tenant_id: uuid.UUID,
    tenant_label: str | None,
    action: str,
    credential_types: list[str],
) -> None:
    audit_logs_crud.record(
        db,
        tenant_id=tenant_id,
        actor=actor,
        action=action,
        entity_type=AuditEntityType.TENANT,
        entity_id=tenant_id,
        entity_label=tenant_label,
        details={"credential_types": sorted(credential_types)},
    )
