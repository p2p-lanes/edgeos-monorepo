from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

REVISION = "b8d4e1c6f2a9"
PREVIOUS = "7f2c6d8e4a91"


def test_outbound_webhook_migration_rls_and_downgrade(
    migration_test_engine, migration_tenant_popup_ids
):
    config = Config("alembic.ini")
    assert (
        ScriptDirectory.from_config(config).get_revision(REVISION).down_revision
        == PREVIOUS
    )
    tenant_id, popup_id = migration_tenant_popup_ids
    # The shared migration database may sit at an older revision left by other
    # migration tests, so start from this revision and roll everything back.
    with migration_test_engine.connect() as connection, connection.begin() as tx:
        config.attributes["connection"] = connection
        command.upgrade(config, REVISION)
        command.downgrade(config, PREVIOUS)
        assert not inspect(connection).has_table("outbound_webhooks")
        command.upgrade(config, REVISION)
        connection.execute(
            text("""
            INSERT INTO outbound_webhooks
              (id, tenant_id, popup_id, name, url_encrypted, signing_secret_encrypted,
               event_types, enabled, created_at, updated_at)
            VALUES (:id, :tenant, :popup, 'test', 'encrypted', 'encrypted',
                    ARRAY['payment.approved'], true, now(), now())
        """),
            {"id": uuid4(), "tenant": tenant_id, "popup": popup_id},
        )
        assert connection.exec_driver_sql("""
            SELECT has_table_privilege('tenant_role', 'outbound_webhooks', 'UPDATE'),
                   has_table_privilege('tenant_viewer_role', 'outbound_webhooks', 'SELECT'),
                   has_table_privilege('tenant_viewer_role', 'outbound_webhooks', 'UPDATE')
        """).one() == (True, True, False)
        connection.exec_driver_sql("SET LOCAL ROLE tenant_role")
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(tenant_id)},
        )
        assert (
            connection.exec_driver_sql(
                "SELECT count(*) FROM outbound_webhooks"
            ).scalar_one()
            == 1
        )
        connection.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"),
            {"tenant": str(uuid4())},
        )
        assert (
            connection.exec_driver_sql(
                "SELECT count(*) FROM outbound_webhooks"
            ).scalar_one()
            == 0
        )
        connection.exec_driver_sql("RESET ROLE")
        tx.rollback()
