"""Store the SimpleFI merchant behind each SimpleFI API key.

When an API key is saved, EdgeOS asks SimpleFI which merchant it belongs to
and keeps its id and name next to the key, so the backoffice can show who a
key pays out to. The webhook public key added in e7b3c9a1f5d2 is looked up in
the same call from now on instead of being pasted by hand.

Revision ID: f3a8c2d6e9b1
Revises: e7b3c9a1f5d2
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a8c2d6e9b1"
down_revision: str | Sequence[str] | None = "e7b3c9a1f5d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("simplefi_merchant_id", "simplefi_merchant_name")


def upgrade() -> None:
    for table in ("popups", "sales_flows"):
        for column in COLUMNS:
            op.add_column(table, sa.Column(column, sa.String(), nullable=True))


def downgrade() -> None:
    for table in ("sales_flows", "popups"):
        for column in reversed(COLUMNS):
            op.drop_column(table, column)
