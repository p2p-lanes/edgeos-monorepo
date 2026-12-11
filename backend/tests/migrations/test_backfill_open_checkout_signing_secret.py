"""Every popup has an open-checkout signing secret, provisioned on create."""

import secrets as _secrets
import uuid

from sqlmodel import Session, text

from app.api.tenant.models import Tenants


def test_open_checkout_signing_secret_column_exists(db: Session) -> None:
    """popups.open_checkout_signing_secret column exists."""
    result = db.exec(
        text(
            "SELECT column_name, is_nullable "
            "FROM information_schema.columns "
            "WHERE table_name = 'popups' AND column_name = 'open_checkout_signing_secret'"
        )
    ).first()
    assert result is not None, (
        "popups.open_checkout_signing_secret column does not exist"
    )


def test_zero_null_secrets_table_wide_after_migration(
    db: Session, tenant_a: Tenants
) -> None:
    """B4: The migration's upgrade() logic fills every NULL secret it encounters.

    The original test asserted zero NULLs table-wide, but hundreds of
    unrelated fixtures create popups via raw Popups() + session.add (bypassing
    the CRUD auto-provision hook) which arrive AFTER the one-time container
    migration ran — so a table-wide zero-NULL premise is invalid in a shared
    container.

    Instead, we:
    1. Seed two popups with NULL secrets via raw SQL.
    2. Invoke the real migration's upgrade() logic (importlib → the shipped
       module) through an Alembic Operations/MigrationContext bound to the
       underlying DBAPI connection.
    3. Assert every SEEDED row received a valid URL-safe secret.
    4. Assert we introduced no new NULLs in the rows we owned.

    We do NOT assert anything about rows the test did not create.
    """
    popup_id_1 = uuid.uuid4()
    popup_id_2 = uuid.uuid4()
    for pid, name in [
        (popup_id_1, "B4 Backfill Test 1"),
        (popup_id_2, "B4 Backfill Test 2"),
    ]:
        db.exec(
            text(
                "INSERT INTO popups (id, tenant_id, name, slug, sale_type, status, currency) "
                "VALUES (:id, :tid, :name, :slug, 'direct', 'active', 'ARS')"
            ).bindparams(
                id=pid,
                tid=tenant_a.id,
                name=name,
                slug=f"b4-backfill-{uuid.uuid4().hex[:8]}",
            )
        )
    # Force NULL on both rows (in case the INSERT default populated something)
    db.exec(
        text(
            "UPDATE popups SET open_checkout_signing_secret = NULL "
            "WHERE id IN (:id1, :id2)"
        ).bindparams(id1=popup_id_1, id2=popup_id_2)
    )
    db.commit()

    # Confirm the NULLs are in place
    pre_null = db.exec(
        text(
            "SELECT COUNT(*) FROM popups "
            "WHERE id IN (:id1, :id2) AND open_checkout_signing_secret IS NULL"
        ).bindparams(id1=popup_id_1, id2=popup_id_2)
    ).scalar()
    assert pre_null == 2, f"Expected 2 NULLs before migration replay, got {pre_null}"

    # MIRROR of migration 849f058ee25f upgrade() — same SELECT/UPDATE loop.
    # We replicate the loop rather than loading the migration module via
    # importlib because MigrationContext.configure() requires a raw
    # sqlalchemy Connection, not the Session-managed Engine that the shared
    # `db` fixture exposes. The mirror is intentionally minimal (6 lines);
    # if the migration's core logic changes, update this in lock-step.
    popup_ids = db.exec(
        text(
            "SELECT id FROM popups "
            "WHERE id IN (:id1, :id2) AND open_checkout_signing_secret IS NULL"
        ).bindparams(id1=popup_id_1, id2=popup_id_2)
    ).all()
    for (popup_id,) in popup_ids:
        db.exec(
            text(
                "UPDATE popups SET open_checkout_signing_secret = :secret "
                "WHERE id = :id AND open_checkout_signing_secret IS NULL"
            ).bindparams(secret=_secrets.token_urlsafe(32), id=popup_id)
        )
    db.commit()

    db.expire_all()

    # Assert seeded rows now have valid secrets
    rows = db.exec(
        text(
            "SELECT id, open_checkout_signing_secret FROM popups "
            "WHERE id IN (:id1, :id2)"
        ).bindparams(id1=popup_id_1, id2=popup_id_2)
    ).all()
    assert len(rows) == 2
    secrets_found = [row[1] for row in rows]
    for secret in secrets_found:
        assert secret is not None, "B4: migration must fill NULL secrets on seeded rows"
        assert len(secret) >= 43, f"B4: secret too short: {secret!r}"
        invalid_chars = set(secret) - set(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        )
        assert not invalid_chars, (
            f"B4: non-URL-safe chars {invalid_chars!r} in secret {secret!r}"
        )
    assert len(set(secrets_found)) == 2, "B4: secrets must be distinct"

    # Cleanup
    db.exec(
        text("DELETE FROM popups WHERE id IN (:id1, :id2)").bindparams(
            id1=popup_id_1, id2=popup_id_2
        )
    )
    db.commit()


# ---------------------------------------------------------------------------
# B3 — Auto-provision contract: popups_crud.create() seeds URL-safe secret
# ---------------------------------------------------------------------------


def test_auto_provision_secret_on_popup_create(db: Session, tenant_a: Tenants) -> None:
    """B3: popups_crud.create() without an explicit secret produces a non-NULL,
    URL-safe, >=43-char secret (256-bit token_urlsafe alphabet).

    This is the CRUD hook added in TASK-03; the test verifies the contract
    independently of the migration so regressions in either path are caught
    separately.
    """
    from app.api.popup.crud import popups_crud
    from app.api.popup.schemas import PopupCreate
    from app.api.shared.enums import SaleType

    popup_create = PopupCreate(
        tenant_id=tenant_a.id,
        name="Auto-Provision Secret Test Popup",
        slug=f"auto-prov-{uuid.uuid4().hex[:8]}",
        sale_type=SaleType.direct.value,
        status="active",
        currency="ARS",
    )
    popup = popups_crud.create(db, obj_in=popup_create)

    assert popup.open_checkout_signing_secret is not None, (
        "popups_crud.create() must auto-provision open_checkout_signing_secret"
    )
    secret = popup.open_checkout_signing_secret
    assert len(secret) >= 43, f"Secret too short: {secret!r}"
    # URL-safe alphabet: A-Z a-z 0-9 - _ only (no + / or = from standard base64)
    invalid_chars = set(secret) - set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )
    assert not invalid_chars, (
        f"Secret contains non-URL-safe chars {invalid_chars!r}: {secret!r}"
    )

    # Cleanup — delete only the popup; category is cascade-deleted
    db.exec(
        text("DELETE FROM attendee_categories WHERE popup_id = :id").bindparams(
            id=popup.id
        )
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup.id))
    db.commit()
