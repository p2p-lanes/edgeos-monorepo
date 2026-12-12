"""Reviewer and approval strategy uniqueness per tier.

A reviewer or strategy only collides within its flow, popup-shared rows still
collide per popup, and the two tiers never collide with each other.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, text

from app.api.tenant.models import Tenants


def _insert_popup(db: Session, tenant_id: uuid.UUID) -> uuid.UUID:
    popup_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO popups (id, tenant_id, name, slug, sale_type, status, currency) "
            "VALUES (:id, :tid, :name, :slug, 'application', 'active', 'ARS')"
        ).bindparams(
            id=popup_id,
            tid=tenant_id,
            name=f"Reviewer Flow Test Popup {popup_id.hex[:8]}",
            slug=f"reviewer-flow-test-{popup_id.hex[:8]}",
        )
    )
    db.commit()
    return popup_id


def _insert_flow(
    db: Session, tenant_id: uuid.UUID, popup_id: uuid.UUID, *, slug: str
) -> uuid.UUID:
    flow_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO sales_flows "
            "(id, tenant_id, popup_id, type, slug, name, visibility, "
            'is_default, "order", reviewers_mode, identity_mode) '
            "VALUES (:id, :tid, :pid, 'application', :slug, :slug, "
            "'portal_listed', false, 0, 'inherit', 'portal_auth')"
        ).bindparams(id=flow_id, tid=tenant_id, pid=popup_id, slug=slug)
    )
    db.commit()
    return flow_id


def _insert_user(db: Session, tenant_id: uuid.UUID, *, email: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO users (id, tenant_id, email, role) "
            "VALUES (:id, :tid, :email, 'admin')"
        ).bindparams(id=user_id, tid=tenant_id, email=email)
    )
    db.commit()
    return user_id


def _insert_reviewer(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    user_id: uuid.UUID,
    flow_id: uuid.UUID | None,
) -> None:
    db.exec(
        text(
            "INSERT INTO popupreviewers "
            "(id, tenant_id, popup_id, user_id, sales_flow_id) "
            "VALUES (:id, :tid, :pid, :uid, :fid)"
        ).bindparams(
            id=uuid.uuid4(), tid=tenant_id, pid=popup_id, uid=user_id, fid=flow_id
        )
    )
    db.commit()


def _insert_strategy(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    flow_id: uuid.UUID | None,
) -> None:
    db.exec(
        text(
            "INSERT INTO approvalstrategies "
            "(id, tenant_id, popup_id, sales_flow_id) "
            "VALUES (:id, :tid, :pid, :fid)"
        ).bindparams(id=uuid.uuid4(), tid=tenant_id, pid=popup_id, fid=flow_id)
    )
    db.commit()


def _cleanup(db: Session, popup_id: uuid.UUID) -> None:
    db.exec(
        text("DELETE FROM popupreviewers WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(
        text("DELETE FROM approvalstrategies WHERE popup_id = :id").bindparams(
            id=popup_id
        )
    )
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestPopupReviewersTwoTierUniqueness:
    def test_same_user_different_flows_both_persist(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")
            user_id = _insert_user(
                db, tenant_a.id, email=f"rev-{popup_id.hex[:8]}@x.io"
            )

            _insert_reviewer(db, tenant_a.id, popup_id, user_id, flow_a)
            # Must not raise — different flow, same user, same popup.
            _insert_reviewer(db, tenant_a.id, popup_id, user_id, flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM popupreviewers "
                    "WHERE popup_id = :pid AND user_id = :uid"
                ).bindparams(pid=popup_id, uid=user_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)

    def test_same_user_same_flow_rejected(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            user_id = _insert_user(
                db, tenant_a.id, email=f"rev-{popup_id.hex[:8]}@x.io"
            )
            _insert_reviewer(db, tenant_a.id, popup_id, user_id, flow_a)

            with pytest.raises(IntegrityError):
                _insert_reviewer(db, tenant_a.id, popup_id, user_id, flow_a)
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_same_user_both_popup_shared_rejected(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Legacy behavior: two NULL-flow rows for the same (popup, user) still collide."""
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            user_id = _insert_user(
                db, tenant_a.id, email=f"rev-{popup_id.hex[:8]}@x.io"
            )
            _insert_reviewer(db, tenant_a.id, popup_id, user_id, None)

            with pytest.raises(IntegrityError):
                _insert_reviewer(db, tenant_a.id, popup_id, user_id, None)
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_popup_shared_and_flow_scoped_same_user_do_not_collide(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            user_id = _insert_user(
                db, tenant_a.id, email=f"rev-{popup_id.hex[:8]}@x.io"
            )
            _insert_reviewer(db, tenant_a.id, popup_id, user_id, None)
            # Must not raise — different tier (flow-scoped vs popup-shared).
            _insert_reviewer(db, tenant_a.id, popup_id, user_id, flow_a)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM popupreviewers "
                    "WHERE popup_id = :pid AND user_id = :uid"
                ).bindparams(pid=popup_id, uid=user_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)


# ---------------------------------------------------------------------------
# Scenario: approvalstrategies two-tier uniqueness against real Postgres
# ---------------------------------------------------------------------------


class TestApprovalStrategiesUniquenessPerFlow:
    """One approval strategy per FLOW.

    This started as a two-tier invariant. sdd/sales-flows-rediseno slice 6
    (`c9e2f4b71d38`) made `sales_flow_id` NOT NULL, which removed the shared
    tier and collapsed the two partial indexes into one.
    """

    def test_different_flows_both_persist(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")

            _insert_strategy(db, tenant_a.id, popup_id, flow_a)
            # Must not raise — different flow, same popup.
            _insert_strategy(db, tenant_a.id, popup_id, flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM approvalstrategies WHERE popup_id = :pid"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)

    def test_same_flow_rejected(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_strategy(db, tenant_a.id, popup_id, flow_a)

            with pytest.raises(IntegrityError):
                _insert_strategy(db, tenant_a.id, popup_id, flow_a)
            db.rollback()
        finally:
            _cleanup(db, popup_id)
