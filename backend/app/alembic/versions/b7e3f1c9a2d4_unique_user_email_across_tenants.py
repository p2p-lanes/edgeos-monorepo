"""Make backoffice user emails unique across all tenants.

Until now ``users`` was unique on ``(lower(email), tenant_id)`` among
non-deleted rows, so one email could hold active users in several tenants
while login picks a single user by email. This migration replaces that index
with a global one on ``lower(email)`` (still partial on ``deleted = false``, so
a soft-deleted user does not block reusing its email).

If active users already share an email the upgrade aborts before changing
anything: which account survives is a product decision, never taken here. The
error reports counts only, never emails.

Revision ID: b7e3f1c9a2d4
Revises: e4c1a9b7d2f3
"""

import sqlalchemy as sa
from alembic import op

revision = "b7e3f1c9a2d4"
down_revision = "e4c1a9b7d2f3"
branch_labels = None
depends_on = None

OLD_INDEX = "uq_user_lower_email_tenant_id_active"
NEW_INDEX = "uq_user_lower_email_active"


def count_shared_active_emails(connection) -> tuple[int, int]:
    """Return (emails shared by several active users, users involved)."""
    row = connection.execute(
        sa.text(
            """
            SELECT count(*) AS emails, coalesce(sum(users), 0) AS users
            FROM (
                SELECT count(*) AS users
                FROM users
                WHERE deleted = false
                GROUP BY lower(email)
                HAVING count(*) > 1
            ) AS shared
            """
        )
    ).one()
    return int(row.emails), int(row.users)


def upgrade() -> None:
    emails, users = count_shared_active_emails(op.get_bind())
    if emails:
        raise RuntimeError(
            "Cannot make user emails unique across tenants: "
            f"{emails} email(s) are shared by {users} active users. Soft-delete "
            "or change the extra accounts (keep one active user per email) and "
            "re-run this migration. Nothing was changed."
        )

    op.execute(
        f"CREATE UNIQUE INDEX {NEW_INDEX} ON users (lower(email)) "
        "WHERE deleted = false"
    )
    op.drop_index(OLD_INDEX, table_name="users")


def downgrade() -> None:
    op.execute(
        f"CREATE UNIQUE INDEX {OLD_INDEX} ON users (lower(email), tenant_id) "
        "WHERE deleted = false"
    )
    op.drop_index(NEW_INDEX, table_name="users")
