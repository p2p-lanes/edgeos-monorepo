"""Use app_effective_tenant_id() in the tenant policies that still read the GUC.

Migration a5601e8133cb rewrote every tenant policy that existed then. Five
tables created later wrote their policy by hand from the previous rule. This
brings them in line with the rest: the tenant comes from the login identity,
and app.tenant_id is only used by logins that belong to no tenant.

Only the policy expressions change; grants, RLS flags and data stay as they
are. New tables should call add_tenant_table_permissions() instead of writing
the policy by hand; tests/migrations/test_schema_contracts.py checks it.

Revision ID: d5a8c3f1e7b4
Revises: 7b1e5c8d42fa
Create Date: 2026-12-28 12:00:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d5a8c3f1e7b4"
down_revision = "7b1e5c8d42fa"
branch_labels = None
depends_on = None

TABLES_WITH_TENANT_ID = (
    "popup_home_pages",
    "popup_third_party_apps",
    "third_party_authorization_codes",
    "third_party_grants",
)


def _alter_policy(table: str, condition: str) -> None:
    op.execute(
        f"ALTER POLICY tenant_isolation_policy_{table} ON public.{table} "
        f"USING ({condition}) WITH CHECK ({condition})"
    )


def upgrade() -> None:
    for table in TABLES_WITH_TENANT_ID:
        _alter_policy(table, "tenant_id = (SELECT public.app_effective_tenant_id())")

    # No tenant_id of its own: a token belongs to the tenant of its grant.
    _alter_policy(
        "third_party_refresh_tokens",
        "EXISTS (SELECT 1 FROM public.third_party_grants g WHERE g.id = grant_id "
        "AND g.tenant_id = (SELECT public.app_effective_tenant_id()))",
    )


def downgrade() -> None:
    # No-op: the previous release works the same with these policies, and
    # restoring the old expressions would weaken tenant isolation.
    pass
