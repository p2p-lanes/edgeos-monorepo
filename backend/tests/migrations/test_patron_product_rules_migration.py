"""Only one patron product and one patron step per scope."""

from sqlmodel import Session


class TestPatronProductRulesMigration:
    """Schema assertions for the patron-product-rules migration."""

    def test_patreon_product_unique_index_is_unique(self, db: Session) -> None:
        """uq_product_patreon_per_popup must be a UNIQUE index."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT ix.indisunique
            FROM pg_indexes pi
            JOIN pg_class c ON c.relname = pi.indexname
            JOIN pg_index ix ON ix.indexrelid = c.oid
            WHERE pi.tablename = 'products'
              AND pi.indexname = 'uq_product_patreon_per_popup'
            """
        ).fetchone()
        assert row is not None, "uq_product_patreon_per_popup not found in pg_index"
        assert row[0] is True, "uq_product_patreon_per_popup must be a unique index"

    def test_patron_step_unique_index_is_unique(self, db: Session) -> None:
        """`uq_ticketing_step_patron_popup_shared` must be a UNIQUE index
        (sdd/sales-flows slice 8 two-tier re-key — see
        `test_patron_step_unique_index_exists` docstring)."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT ix.indisunique
            FROM pg_indexes pi
            JOIN pg_class c ON c.relname = pi.indexname
            JOIN pg_index ix ON ix.indexrelid = c.oid
            WHERE pi.tablename = 'ticketingsteps'
              AND pi.indexname = 'uq_ticketing_step_patron_flow'
            """
        ).fetchone()
        assert row is not None, "uq_ticketing_step_patron_flow not found in pg_index"
        assert row[0] is True, (
            "uq_ticketing_step_patron_popup_shared must be a unique index"
        )
