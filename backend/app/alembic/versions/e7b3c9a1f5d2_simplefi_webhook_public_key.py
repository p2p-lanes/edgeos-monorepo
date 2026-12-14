"""Add the SimpleFI webhook public key next to each SimpleFI API key.

SimpleFI signs every notification with the merchant's Ed25519 private key.
The matching public key is stored wherever a SimpleFI API key is, so the
webhook checks a notification with the key of the same account that created
the payment. NULL means notifications for that account cannot be
signature-checked.

Revision ID: e7b3c9a1f5d2
Revises: d4e8a2c6f1b3
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3c9a1f5d2"
down_revision: str | Sequence[str] | None = "d4e8a2c6f1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("popups", "sales_flows"):
        op.add_column(
            table,
            sa.Column("simplefi_webhook_public_key", sa.String(), nullable=True),
        )


def downgrade() -> None:
    for table in ("sales_flows", "popups"):
        op.drop_column(table, "simplefi_webhook_public_key")
