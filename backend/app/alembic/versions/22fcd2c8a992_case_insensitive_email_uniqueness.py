"""Make email uniqueness case-insensitive on identity tables.

The unique keys on ``humans``, ``pending_humans``, ``users`` and
``group_whitelisted_emails`` compared emails byte for byte, so "Ana@x.com" and
"ana@x.com" could coexist as two different people in the same tenant. This
migration:

1. Aborts, without changing anything, if any of those tables already holds
   rows whose emails only differ by case or surrounding whitespace. Those rows
   are distinct records with their own history (applications, payments,
   attendees...) and must be merged by hand under review, never collapsed
   automatically here.
2. Backfills ``lower(btrim(email))`` on the identity tables and on the email
   columns that are matched against them (attendees, carts, invites).
3. Replaces the case-sensitive unique keys with unique indexes on
   ``lower(email)``.

Revision ID: 22fcd2c8a992
Revises: c3a9e2f71d40
"""

import sqlalchemy as sa
from alembic import op

revision = "22fcd2c8a992"
down_revision = "c3a9e2f71d40"
branch_labels = None
depends_on = None

# Unique keys rebuilt on lower(email). ``scope`` is the column the email is
# unique within, ``where`` the partial-index predicate, and ``old_*`` describe
# the case-sensitive key so the downgrade restores it exactly.
UNIQUE_KEYS = (
    {
        "table": "humans",
        "scope": "tenant_id",
        "where": None,
        "old_name": "uq_human_email_tenant_id",
        "old_kind": "constraint",
        "old_columns": ["email", "tenant_id"],
        "new_name": "uq_humans_lower_email_tenant_id",
        "new_columns": "lower(email), tenant_id",
    },
    {
        "table": "pending_humans",
        "scope": "tenant_id",
        "where": None,
        "old_name": "uq_pending_human_email_tenant_id",
        "old_kind": "constraint",
        "old_columns": ["email", "tenant_id"],
        "new_name": "uq_pending_humans_lower_email_tenant_id",
        "new_columns": "lower(email), tenant_id",
    },
    {
        "table": "users",
        "scope": "tenant_id",
        "where": "deleted = false",
        "old_name": "uq_user_email_tenant_id_active",
        "old_kind": "index",
        "old_columns": ["email", "tenant_id"],
        "new_name": "uq_user_lower_email_tenant_id_active",
        "new_columns": "lower(email), tenant_id",
    },
    {
        "table": "group_whitelisted_emails",
        "scope": "group_id",
        "where": None,
        "old_name": "uq_group_whitelisted_email",
        "old_kind": "constraint",
        "old_columns": ["group_id", "email"],
        "new_name": "uq_group_whitelisted_lower_email",
        "new_columns": "group_id, lower(email)",
    },
)

# Email columns that are not unique but are looked up against the identity
# tables; normalizing them is always safe.
NON_UNIQUE_EMAIL_COLUMNS = (
    ("attendees", "email"),
    ("carts", "email"),
    ("invites", "recipient_email"),
)

MAX_REPORTED_GROUPS = 20


def find_case_insensitive_duplicates(connection) -> dict[str, list]:
    """Return, per table, the groups of row ids that collide once normalized.

    Only ids and scope ids are reported: never the emails themselves, so the
    failure message is safe to paste into logs, tickets and CI output.
    """
    found: dict[str, list] = {}
    for key in UNIQUE_KEYS:
        where = f"WHERE {key['where']}" if key["where"] else ""
        rows = connection.execute(
            sa.text(
                f"""
                SELECT {key["scope"]} AS scope_id,
                       array_agg(id::text ORDER BY id) AS ids
                FROM {key["table"]}
                {where}
                GROUP BY {key["scope"]}, lower(btrim(email))
                HAVING count(*) > 1
                ORDER BY {key["scope"]}
                """
            )
        ).all()
        if rows:
            found[key["table"]] = rows
    return found


def upgrade() -> None:
    connection = op.get_bind()

    duplicates = find_case_insensitive_duplicates(connection)
    if duplicates:
        details = []
        for table, rows in duplicates.items():
            sample = "; ".join(
                f"scope={row.scope_id} ids={','.join(row.ids)}"
                for row in rows[:MAX_REPORTED_GROUPS]
            )
            details.append(f"{table}: {len(rows)} group(s) [{sample}]")
        raise RuntimeError(
            "Cannot make email uniqueness case-insensitive: rows whose emails "
            "differ only by case or whitespace already exist. They are separate "
            "records with their own history and must be merged by hand (re-point "
            "every reference to the surviving row, then delete the other) before "
            "re-running this migration. Nothing was changed. "
            + " | ".join(details)
        )

    for key in UNIQUE_KEYS:
        op.execute(
            f"UPDATE {key['table']} SET email = lower(btrim(email)) "
            "WHERE email <> lower(btrim(email))"
        )
    for table, column in NON_UNIQUE_EMAIL_COLUMNS:
        op.execute(
            f"UPDATE {table} SET {column} = lower(btrim({column})) "
            f"WHERE {column} <> lower(btrim({column}))"
        )

    for key in UNIQUE_KEYS:
        if key["old_kind"] == "constraint":
            op.drop_constraint(key["old_name"], key["table"], type_="unique")
        else:
            op.drop_index(key["old_name"], table_name=key["table"])
        where = f" WHERE {key['where']}" if key["where"] else ""
        op.execute(
            f"CREATE UNIQUE INDEX {key['new_name']} "
            f"ON {key['table']} ({key['new_columns']}){where}"
        )


def downgrade() -> None:
    # Emails stay lowercased: the original spelling is not recoverable, and a
    # lowercased email is valid under the old case-sensitive keys.
    for key in UNIQUE_KEYS:
        op.drop_index(key["new_name"], table_name=key["table"])
        if key["old_kind"] == "constraint":
            op.create_unique_constraint(
                key["old_name"], key["table"], key["old_columns"]
            )
        else:
            op.create_index(
                key["old_name"],
                key["table"],
                key["old_columns"],
                unique=True,
                postgresql_where=sa.text(key["where"]),
            )
