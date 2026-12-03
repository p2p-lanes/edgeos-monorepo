"""Add tenant-scoped outbound webhooks.

Revision ID: b8d4e1c6f2a9
Revises: 7f2c6d8e4a91
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.alembic.utils import add_tenant_table_permissions

revision = "b8d4e1c6f2a9"
down_revision = "7f2c6d8e4a91"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outbound_webhooks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "popup_id", sa.Uuid(), sa.ForeignKey("popups.id", ondelete="CASCADE")
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("url_encrypted", sa.Text(), nullable=False),
        sa.Column("signing_secret_encrypted", sa.Text(), nullable=False),
        sa.Column("event_types", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_delivery_at", sa.DateTime(timezone=True)),
        sa.Column("last_delivery_status", sa.String(32)),
    )
    op.create_index(
        "ix_outbound_webhooks_tenant_id", "outbound_webhooks", ["tenant_id"]
    )
    op.create_index("ix_outbound_webhooks_popup_id", "outbound_webhooks", ["popup_id"])
    op.create_index(
        "ix_outbound_webhooks_enabled_tenant_popup",
        "outbound_webhooks",
        ["tenant_id", "popup_id"],
        postgresql_where=sa.text("enabled"),
    )
    add_tenant_table_permissions("outbound_webhooks")


def downgrade() -> None:
    # PostgreSQL also drops the table's policy, grants, and indexes.
    op.drop_table("outbound_webhooks")
