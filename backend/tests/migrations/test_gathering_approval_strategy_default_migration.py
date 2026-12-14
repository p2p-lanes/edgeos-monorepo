"""Approval strategy defaults and the shared/flow uniqueness indexes."""

from sqlmodel import Session

from app.alembic.versions import (
    a6f4c2e9d1b7_gathering_approval_strategy_default as migration,
)


def test_sales_flow_ownership_is_nullable_and_auto_accept_is_the_default(
    db: Session,
) -> None:
    row = (
        db.connection()
        .exec_driver_sql(
            """
        SELECT is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = 'approvalstrategies'
          AND column_name = 'sales_flow_id'
        """
        )
        .one()
    )
    strategy_default = (
        db.connection()
        .exec_driver_sql(
            """
        SELECT column_default
        FROM information_schema.columns
        WHERE table_name = 'approvalstrategies'
          AND column_name = 'strategy_type'
        """
        )
        .scalar_one()
    )

    assert row[0] == "YES"
    assert migration.AUTO_ACCEPT_DB_VALUE in strategy_default


def test_shared_and_flow_strategy_unique_indexes_exist(db: Session) -> None:
    rows = (
        db.connection()
        .exec_driver_sql(
            """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE tablename = 'approvalstrategies'
          AND indexname IN (
            'uq_approval_strategy_flow',
            'uq_approval_strategy_popup_shared'
          )
        """
        )
        .all()
    )
    indexes = {row[0]: row[1] for row in rows}

    assert "sales_flow_id IS NOT NULL" in indexes["uq_approval_strategy_flow"]
    assert "sales_flow_id IS NULL" in indexes["uq_approval_strategy_popup_shared"]
