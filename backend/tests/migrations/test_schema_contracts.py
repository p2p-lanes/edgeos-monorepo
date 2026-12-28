"""Schema rules at head that application code relies on.

These checks read the database the main suite migrates to head once per
session: no downgrades and no extra containers. Downgrades are not run in
production, so a migration's own data test is dropped once it has shipped and
only the lasting rule it introduced is kept here.
"""

import uuid

from sqlalchemy import Engine, inspect, text


def _index_definition(connection, name: str) -> str | None:
    return connection.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
        {"name": name},
    ).scalar_one_or_none()


def test_emails_are_unique_case_insensitively(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        for name in (
            "uq_humans_lower_email_tenant_id",
            "uq_pending_humans_lower_email_tenant_id",
            "uq_user_lower_email_active",
            "uq_group_whitelisted_lower_email",
        ):
            definition = _index_definition(connection, name)
            assert definition is not None, name
            assert "UNIQUE" in definition and "lower(" in definition, definition
        assert _index_definition(connection, "uq_human_email_tenant_id") is None


def test_user_emails_are_unique_across_tenants(test_engine: Engine) -> None:
    """One active backoffice user per email, whatever the tenant."""
    with test_engine.connect() as connection:
        definition = _index_definition(connection, "uq_user_lower_email_active")
        assert (
            _index_definition(connection, "uq_user_lower_email_tenant_id_active")
            is None
        )
    assert definition is not None
    assert "UNIQUE" in definition and "tenant_id" not in definition, definition
    assert "WHERE (deleted = false)" in definition, definition


def test_users_plain_email_index_is_not_unique(test_engine: Engine) -> None:
    """Uniqueness lives in the partial index: soft-deleted rows may repeat."""
    with test_engine.connect() as connection:
        is_unique = connection.execute(
            text(
                "SELECT indisunique FROM pg_index "
                "WHERE indexrelid = to_regclass('public.ix_users_email')"
            )
        ).scalar_one_or_none()
    assert is_unique is False


def test_event_settings_are_deleted_with_their_popup(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        foreign_key = next(
            fk
            for fk in inspect(connection).get_foreign_keys("event_settings")
            if fk["constrained_columns"] == ["popup_id"]
        )
    assert foreign_key["options"]["ondelete"] == "CASCADE"


def test_outbound_webhooks_are_tenant_isolated(test_engine: Engine) -> None:
    tenant_id, popup_id = uuid.uuid4(), uuid.uuid4()
    with test_engine.connect() as connection, connection.begin() as tx:
        connection.execute(
            text("INSERT INTO tenants (id, name, slug) VALUES (:id, 'Hooks', :slug)"),
            {"id": tenant_id, "slug": f"hooks-{tenant_id}"},
        )
        connection.execute(
            text(
                "INSERT INTO popups (id, tenant_id, name, slug, status) "
                "VALUES (:id, :tenant, 'Hooks', :slug, 'draft')"
            ),
            {"id": popup_id, "tenant": tenant_id, "slug": f"hooks-{popup_id}"},
        )
        connection.execute(
            text("""
            INSERT INTO outbound_webhooks
              (id, tenant_id, popup_id, name, url_encrypted, signing_secret_encrypted,
               event_types, enabled, created_at, updated_at)
            VALUES (:id, :tenant, :popup, 'test', 'encrypted', 'encrypted',
                    ARRAY['payment.approved'], true, now(), now())
            """),
            {"id": uuid.uuid4(), "tenant": tenant_id, "popup": popup_id},
        )
        assert connection.exec_driver_sql("""
            SELECT has_table_privilege('tenant_role', 'outbound_webhooks', 'UPDATE'),
                   has_table_privilege('tenant_viewer_role', 'outbound_webhooks', 'SELECT'),
                   has_table_privilege('tenant_viewer_role', 'outbound_webhooks', 'UPDATE')
        """).one() == (True, True, False)

        connection.exec_driver_sql("SET LOCAL ROLE tenant_role")
        for current_tenant, visible in ((tenant_id, 1), (uuid.uuid4(), 0)):
            connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": str(current_tenant)},
            )
            count = connection.exec_driver_sql(
                "SELECT count(*) FROM outbound_webhooks"
            ).scalar_one()
            assert count == visible
        tx.rollback()


def test_policies_take_the_tenant_from_the_login(test_engine: Engine) -> None:
    """A policy that reads app.tenant_id directly trusts a client-set value.

    If this fails for a new table, create its policy with
    add_tenant_table_permissions() instead of writing it by hand.
    """
    with test_engine.connect() as connection:
        policies = connection.exec_driver_sql(
            "SELECT tablename, policyname, qual, with_check FROM pg_policies "
            "WHERE schemaname = 'public'"
        ).all()
    assert policies
    offenders = [
        f"{table}.{policy}"
        for table, policy, *expressions in policies
        # A missing WITH CHECK falls back to USING.
        if any(
            "app_effective_tenant_id()" not in expression
            or "current_setting" in expression
            for expression in expressions
            if expression is not None
        )
    ]
    assert offenders == []


def test_relations_open_to_tenant_logins_have_rls(test_engine: Engine) -> None:
    """Without RLS, a grant to a tenant role exposes every tenant's rows."""
    with test_engine.connect() as connection:
        offenders = (
            connection.exec_driver_sql("""
            SELECT DISTINCT c.relname
            FROM pg_class c
            CROSS JOIN (VALUES ('tenant_role'), ('tenant_viewer_role')) AS r(role)
            WHERE c.relnamespace = 'public'::regnamespace
              AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
              AND NOT c.relrowsecurity
              AND (has_any_column_privilege(r.role, c.oid, 'SELECT, INSERT, UPDATE')
                   OR has_table_privilege(r.role, c.oid, 'DELETE'))
            ORDER BY c.relname
            """)
            .scalars()
            .all()
        )
    assert offenders == []
