"""Unique (payment_id, external_payment_id) on payment_installments.

Prevents the same SimpleFI payment request from being recorded twice as an
installment of the same payment, which inflated ``installments_paid``.

Fails loudly if duplicates already exist: they must be reviewed and cleaned up
by hand (each row can carry its own amount/paid_at), not deleted blindly here.

Revision ID: c3a9e2f71d40
Revises: b8d4e1c6f2a9
"""

import sqlalchemy as sa
from alembic import op

revision = "c3a9e2f71d40"
down_revision = "b8d4e1c6f2a9"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "uq_payment_installments_payment_external_payment_id"


def upgrade() -> None:
    duplicates = (
        op.get_bind()
        .execute(
            sa.text(
                """
                SELECT payment_id, external_payment_id, count(*) AS n
                FROM payment_installments
                GROUP BY payment_id, external_payment_id
                HAVING count(*) > 1
                ORDER BY payment_id
                LIMIT 20
                """
            )
        )
        .all()
    )
    if duplicates:
        sample = ", ".join(
            f"(payment_id={row.payment_id}, external_payment_id={row.external_payment_id}, n={row.n})"
            for row in duplicates
        )
        raise RuntimeError(
            "Cannot add UNIQUE (payment_id, external_payment_id) to "
            "payment_installments: duplicate installment rows exist. Review and "
            "remove the duplicates (and re-sync payments.installments_paid) "
            f"before re-running this migration. First duplicates: {sample}"
        )

    op.create_unique_constraint(
        CONSTRAINT_NAME,
        "payment_installments",
        ["payment_id", "external_payment_id"],
    )


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "payment_installments", type_="unique")
