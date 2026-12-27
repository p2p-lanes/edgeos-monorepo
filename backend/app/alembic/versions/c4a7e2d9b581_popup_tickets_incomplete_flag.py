"""Popup flag for gatherings whose ticket records are incomplete.

Adds ``popups.tickets_incomplete``. Existing popups start with it off, so
nothing changes until an organizer turns it on.

Revision ID: c4a7e2d9b581
Revises: 2a3f6419e975
Create Date: 2026-12-22 21:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c4a7e2d9b581"
down_revision = "2a3f6419e975"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "popups",
        sa.Column(
            "tickets_incomplete",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade():
    op.drop_column("popups", "tickets_incomplete")
