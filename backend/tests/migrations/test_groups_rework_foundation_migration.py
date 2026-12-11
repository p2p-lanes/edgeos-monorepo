"""Group, invite and referral indexes, and RLS on invites."""

from sqlmodel import Session


class TestGroupsReworkFoundationMigration:
    """Schema assertions for the groups-rework PR-1 DB foundation migration."""

    # -----------------------------------------------------------------------
    # events table — group_id column and index
    # -----------------------------------------------------------------------

    def test_events_group_start_index_exists(self, db: Session) -> None:
        """ix_events_group_start partial index must exist on events."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'events'
              AND indexname = 'ix_events_group_start'
            """
        ).fetchone()
        assert row is not None, (
            "Index 'ix_events_group_start' not found on events table."
        )

    # -----------------------------------------------------------------------
    # applications table — invite_id, referral_id columns
    # -----------------------------------------------------------------------

    def test_applications_invite_id_partial_index_exists(self, db: Session) -> None:
        """ix_applications_invite_id partial index must exist on applications."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'applications'
              AND indexname = 'ix_applications_invite_id'
            """
        ).fetchone()
        assert row is not None, (
            "Index 'ix_applications_invite_id' not found on applications."
        )

    def test_applications_referral_id_partial_index_exists(self, db: Session) -> None:
        """ix_applications_referral_id partial index must exist on applications."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'applications'
              AND indexname = 'ix_applications_referral_id'
            """
        ).fetchone()
        assert row is not None, (
            "Index 'ix_applications_referral_id' not found on applications."
        )

    # -----------------------------------------------------------------------
    # invites table — existence, key columns, indexes, RLS
    # -----------------------------------------------------------------------

    def test_invites_popup_token_unique_index_exists(self, db: Session) -> None:
        """uq_invites_popup_token unique index must exist on invites."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'invites'
              AND indexname = 'uq_invites_popup_token'
            """
        ).fetchone()
        assert row is not None, (
            "Unique index 'uq_invites_popup_token' not found on invites."
        )

    def test_invites_legacy_migrated_partial_unique_index_exists(
        self, db: Session
    ) -> None:
        """uq_invites_legacy_group_id partial unique index must exist on invites."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE tablename = 'invites'
              AND indexname = 'uq_invites_legacy_group_id'
            """
        ).fetchone()
        assert row is not None, (
            "Partial unique index 'uq_invites_legacy_group_id' not found on invites."
        )

    def test_invites_rls_policy_exists(self, db: Session) -> None:
        """RLS policy tenant_isolation_policy_invites must exist on invites."""
        conn = db.connection()
        row = conn.exec_driver_sql(
            """
            SELECT policyname
            FROM pg_policies
            WHERE tablename = 'invites'
              AND schemaname = 'public'
              AND policyname = 'tenant_isolation_policy_invites'
            """
        ).fetchone()
        assert row is not None, (
            "RLS policy 'tenant_isolation_policy_invites' not found on invites. "
            "add_tenant_table_permissions('invites') was not called."
        )
