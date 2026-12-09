"""Migration coverage for case-insensitive email uniqueness (22fcd2c8a992)."""

import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

REVISION = "22fcd2c8a992"
PREVIOUS_REVISION = "c3a9e2f71d40"


def _config(connection) -> Config:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    return config


def _to_previous_revision(connection) -> None:
    # Other migration tests leave the shared database at older revisions.
    command.upgrade(_config(connection), "head")
    command.downgrade(_config(connection), PREVIOUS_REVISION)


def _insert_human(connection, tenant_id: uuid.UUID, email: str) -> uuid.UUID:
    human_id = uuid.uuid4()
    connection.execute(
        text(
            "INSERT INTO humans (id, tenant_id, email, auth_attempts, rating, "
            "public_profile_enabled) "
            "VALUES (:id, :tenant, :email, 0, 'unrated', false)"
        ),
        {"id": human_id, "tenant": tenant_id, "email": email},
    )
    return human_id


def _index_definition(connection, name: str) -> str | None:
    return connection.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
        {"name": name},
    ).scalar_one_or_none()


def test_head_has_lower_email_unique_indexes(migration_test_engine) -> None:
    with migration_test_engine.begin() as connection:
        command.upgrade(_config(connection), "head")
        for name in (
            "uq_humans_lower_email_tenant_id",
            "uq_pending_humans_lower_email_tenant_id",
            "uq_user_lower_email_tenant_id_active",
            "uq_group_whitelisted_lower_email",
        ):
            definition = _index_definition(connection, name)
            assert definition is not None, name
            assert "UNIQUE" in definition and "lower(" in definition, definition
        assert _index_definition(connection, "uq_human_email_tenant_id") is None


def test_upgrade_aborts_on_case_only_duplicates(
    migration_test_engine, migration_tenant_popup_ids
) -> None:
    tenant_id, _ = migration_tenant_popup_ids
    local = f"dup.{uuid.uuid4().hex[:8]}"

    with pytest.raises(RuntimeError) as excinfo:
        # The failure rolls the whole transaction back, downgrade included, so
        # the shared migration database is left at head.
        with migration_test_engine.begin() as connection:
            _to_previous_revision(connection)
            first = _insert_human(connection, tenant_id, f"{local}@example.com")
            second = _insert_human(
                connection, tenant_id, f"{local.upper()}@Example.com"
            )
            command.upgrade(_config(connection), REVISION)

    message = str(excinfo.value)
    assert "humans: 1 group(s)" in message
    assert str(first) in message and str(second) in message
    # Safe to log: the colliding emails themselves are never echoed.
    assert local not in message.lower()

    with migration_test_engine.connect() as connection:
        assert (
            _index_definition(connection, "uq_humans_lower_email_tenant_id") is not None
        )
        remaining = connection.execute(
            text("SELECT count(*) FROM humans WHERE id IN (:a, :b)"),
            {"a": first, "b": second},
        ).scalar_one()
        assert remaining == 0


def test_upgrade_backfills_lowercase_emails(
    migration_test_engine, migration_tenant_popup_ids
) -> None:
    tenant_id, _ = migration_tenant_popup_ids
    email = f"  Mixed.{uuid.uuid4().hex[:8]}@Example.COM "

    with migration_test_engine.begin() as connection:
        _to_previous_revision(connection)
        human_id = _insert_human(connection, tenant_id, email)
        command.upgrade(_config(connection), REVISION)

        stored = connection.execute(
            text("SELECT email FROM humans WHERE id = :id"), {"id": human_id}
        ).scalar_one()
        assert stored == email.strip().lower()

        connection.execute(text("DELETE FROM humans WHERE id = :id"), {"id": human_id})


def test_downgrade_restores_case_sensitive_keys(migration_test_engine) -> None:
    with migration_test_engine.begin() as connection:
        _to_previous_revision(connection)
        assert _index_definition(connection, "uq_human_email_tenant_id") is not None
        assert (
            _index_definition(connection, "uq_user_email_tenant_id_active") is not None
        )
        assert _index_definition(connection, "uq_humans_lower_email_tenant_id") is None
        command.upgrade(_config(connection), REVISION)
