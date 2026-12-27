"""Add published tenant themes and private drafts at all three levels.

Revision ID: d7b9e5a410c2
Revises: f3a8c2d6e9b1
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d7b9e5a410c2"
down_revision = "f3a8c2d6e9b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("theme_config", JSONB, nullable=True))
    for table in ("tenants", "popups", "sales_flows"):
        op.add_column(table, sa.Column("theme_draft_config", JSONB, nullable=True))


def downgrade() -> None:
    for table in ("sales_flows", "popups", "tenants"):
        op.drop_column(table, "theme_draft_config")
    op.drop_column("tenants", "theme_config")
