"""Let checkout step watermarks follow the step title by default.

Steps that still carry the old seeded watermark word get an empty watermark,
which the portal renders as the step title. Watermarks an admin wrote stay.
Translations of the cleared watermarks are dropped too, so a translated
default word does not come back on top of the title.

Revision ID: e4c1a9b7d2f3
Revises: d7b9e5a410c2
"""

from alembic import op

revision = "e4c1a9b7d2f3"
down_revision = "d7b9e5a410c2"
branch_labels = None
depends_on = None

# The watermarks seeded before this revision, per step type.
_OLD_DEFAULTS = {
    "tickets": "Passes",
    "housing": "Housing",
    "merch": "Merch",
    "patron": "Patron",
    "buyer": "Your info",
    "confirm": "Confirm",
}

_DEFAULTS_VALUES = ", ".join(
    f"('{step_type}', '{watermark}')" for step_type, watermark in _OLD_DEFAULTS.items()
)


def upgrade() -> None:
    op.execute(
        f"""
        WITH defaults(step_type, watermark) AS (VALUES {_DEFAULTS_VALUES}),
        cleared AS (
            UPDATE ticketingsteps AS s
            SET watermark = NULL
            FROM defaults AS d
            WHERE s.step_type = d.step_type AND s.watermark = d.watermark
            RETURNING s.id
        )
        UPDATE translations AS t
        SET data = t.data - 'watermark'
        FROM cleared
        WHERE t.entity_type = 'ticketing_step'
          AND t.entity_id = cleared.id
          AND t.data ? 'watermark'
        """
    )


def downgrade() -> None:
    # Best effort: put the seeded word back on steps without a watermark.
    # Dropped translations stay gone.
    op.execute(
        f"""
        WITH defaults(step_type, watermark) AS (VALUES {_DEFAULTS_VALUES})
        UPDATE ticketingsteps AS s
        SET watermark = d.watermark
        FROM defaults AS d
        WHERE s.step_type = d.step_type AND s.watermark IS NULL
        """
    )
