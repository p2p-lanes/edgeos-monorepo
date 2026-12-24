"""Popup setting for who can open the event calendar.

Adds ``popups.calendar_access``, which replaces the ``events_enabled`` switch.
Popups keep what they had: calendars stay public, and popups with the events
module turned off become closed.

``events_enabled`` stays in the table, unused, so the previous release keeps
working while this one rolls out. A later migration can drop it.

Revision ID: 7b1e5c8d42fa
Revises: c4a7e2d9b581
Create Date: 2026-12-24 00:30:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "7b1e5c8d42fa"
down_revision = "c4a7e2d9b581"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "popups",
        sa.Column(
            "calendar_access",
            sa.String(),
            nullable=False,
            server_default=sa.text("'public'"),
        ),
    )
    op.execute(
        "UPDATE popups SET calendar_access = 'closed' WHERE events_enabled IS FALSE"
    )


def downgrade():
    op.execute("UPDATE popups SET events_enabled = (calendar_access <> 'closed')")
    op.drop_column("popups", "calendar_access")
