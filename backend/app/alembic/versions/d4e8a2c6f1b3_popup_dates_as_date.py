"""Store popup start and end dates as calendar dates.

``popups.start_date`` and ``popups.end_date`` held a naive ``timestamp`` at
midnight, but they mean calendar days: clients had to guess a timezone to
read them back and could show the wrong day. ``::date`` keeps the stored day,
the same day users saw before this change.

Revision ID: d4e8a2c6f1b3
Revises: 22fcd2c8a992
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e8a2c6f1b3"
down_revision = "22fcd2c8a992"
branch_labels = None
depends_on = None

COLUMNS = ("start_date", "end_date")


def upgrade() -> None:
    for column in COLUMNS:
        op.alter_column(
            "popups",
            column,
            type_=sa.Date(),
            existing_type=sa.DateTime(),
            existing_nullable=True,
            postgresql_using=f"{column}::date",
        )


def downgrade() -> None:
    for column in COLUMNS:
        op.alter_column(
            "popups",
            column,
            type_=sa.DateTime(),
            existing_type=sa.Date(),
            existing_nullable=True,
            postgresql_using=f"{column}::timestamp",
        )
