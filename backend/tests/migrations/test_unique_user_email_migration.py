"""Migration b7e3f1c9a2d4: user emails unique across tenants.

Each test runs the migration functions inside a transaction that is rolled
back, so the session database stays at head.
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, text

_MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "app/alembic/versions/b7e3f1c9a2d4_unique_user_email_across_tenants.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("unique_user_email", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration = _load_migration()


def _index_exists(connection, name: str) -> bool:
    return (
        connection.execute(
            text("SELECT 1 FROM pg_indexes WHERE indexname = :name"), {"name": name}
        ).first()
        is not None
    )


def _insert_tenant(connection) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    connection.execute(
        text("INSERT INTO tenants (id, name, slug) VALUES (:id, 'Mig', :slug)"),
        {"id": tenant_id, "slug": f"mig-{tenant_id.hex[:12]}"},
    )
    return tenant_id


def _insert_user(connection, email: str, tenant_id: uuid.UUID, deleted=False):
    connection.execute(
        text(
            "INSERT INTO users (id, email, role, tenant_id, deleted, auth_attempts) "
            "VALUES (:id, :email, 'VIEWER', :tenant, :deleted, 0)"
        ),
        {
            "id": uuid.uuid4(),
            "email": email,
            "tenant": tenant_id,
            "deleted": deleted,
        },
    )


def _run(connection, step) -> None:
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        step()


def test_downgrade_then_upgrade_round_trips(test_engine: Engine) -> None:
    with test_engine.connect() as connection, connection.begin() as tx:
        _run(connection, migration.downgrade)
        assert _index_exists(connection, migration.OLD_INDEX)
        assert not _index_exists(connection, migration.NEW_INDEX)

        # The old per-tenant rule allows one email in two tenants...
        email = f"mig-{uuid.uuid4().hex[:8]}@test.com"
        _insert_user(connection, email, _insert_tenant(connection))
        _insert_user(connection, email, _insert_tenant(connection))
        assert migration.count_shared_active_emails(connection) == (1, 2)

        # ...which the upgrade refuses to collapse, reporting counts only.
        with pytest.raises(RuntimeError) as exc_info:
            _run(connection, migration.upgrade)
        message = str(exc_info.value)
        assert "1 email(s) are shared by 2 active users" in message
        assert email not in message
        assert _index_exists(connection, migration.OLD_INDEX)
        assert not _index_exists(connection, migration.NEW_INDEX)

        # Once only one is active (the other soft-deleted) it applies.
        connection.execute(
            text(
                "UPDATE users SET deleted = true WHERE id = ("
                "SELECT id FROM users WHERE email = :email LIMIT 1)"
            ),
            {"email": email},
        )
        _run(connection, migration.upgrade)
        assert _index_exists(connection, migration.NEW_INDEX)
        assert not _index_exists(connection, migration.OLD_INDEX)
        tx.rollback()
