"""Applications are unique per (human, sales flow).

A human may apply to several flows of one popup but only once per flow, and
every application must name its flow.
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
            name=f"Rekey Test Popup {popup_id.hex[:8]}",
            slug=f"rekey-test-{popup_id.hex[:8]}",
        )
    )
    db.commit()
    return popup_id


def _insert_flow(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    *,
    slug: str,
    is_default: bool,
) -> uuid.UUID:
    flow_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO sales_flows "
            "(id, tenant_id, popup_id, type, slug, name, visibility, "
            'is_default, "order", reviewers_mode, identity_mode) '
            "VALUES (:id, :tid, :pid, 'application', :slug, :name, "
            "'portal_listed', :is_default, 0, 'inherit', 'portal_auth')"
        ).bindparams(
            id=flow_id,
            tid=tenant_id,
            pid=popup_id,
            slug=slug,
            name=slug,
            is_default=is_default,
        )
    )
    db.commit()
    return flow_id


def _insert_human(db: Session, tenant_id: uuid.UUID) -> uuid.UUID:
    human_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO humans (id, tenant_id, email) VALUES (:id, :tid, :email)"
        ).bindparams(
            id=human_id,
            tid=tenant_id,
            email=f"rekey-test-{human_id.hex[:8]}@example.com",
        )
    )
    db.commit()
    return human_id


def _insert_application(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    human_id: uuid.UUID,
    sales_flow_id: uuid.UUID | None,
) -> uuid.UUID:
    application_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO applications (id, tenant_id, popup_id, human_id, sales_flow_id) "
            "VALUES (:id, :tid, :pid, :hid, :fid)"
        ).bindparams(
            id=application_id,
            tid=tenant_id,
            pid=popup_id,
            hid=human_id,
            fid=sales_flow_id,
        )
    )
    db.commit()
    return application_id


def _cleanup(db: Session, popup_id: uuid.UUID, human_id: uuid.UUID) -> None:
    db.rollback()
    db.exec(
        text("DELETE FROM applications WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM humans WHERE id = :id").bindparams(id=human_id))
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestFlowScopedUniqueness:
    def test_same_human_same_popup_different_flow_both_persist(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """The behavioral proof of G2: a human can have two applications in
        the SAME popup as long as they belong to different sales flows."""
        popup_id = _insert_popup(db, tenant_a.id)
        human_id = _insert_human(db, tenant_a.id)
        try:
            flow_a = _insert_flow(
                db, tenant_a.id, popup_id, slug="flow-a", is_default=True
            )
            flow_b = _insert_flow(
                db, tenant_a.id, popup_id, slug="flow-b", is_default=False
            )

            app_a = _insert_application(db, tenant_a.id, popup_id, human_id, flow_a)
            app_b = _insert_application(db, tenant_a.id, popup_id, human_id, flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM applications WHERE id IN (:a, :b)"
                ).bindparams(a=app_a, b=app_b)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id, human_id)

    def test_same_human_same_flow_rejected(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Same (human_id, sales_flow_id) pair is still rejected — G2 is
        per-flow, not unlimited."""
        popup_id = _insert_popup(db, tenant_a.id)
        human_id = _insert_human(db, tenant_a.id)
        try:
            flow_id = _insert_flow(
                db, tenant_a.id, popup_id, slug="only-flow", is_default=True
            )
            _insert_application(db, tenant_a.id, popup_id, human_id, flow_id)
            with pytest.raises(IntegrityError):
                _insert_application(db, tenant_a.id, popup_id, human_id, flow_id)
            db.rollback()
        finally:
            _cleanup(db, popup_id, human_id)

    def test_a_null_flow_can_no_longer_be_written(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """The NULL exemption this constraint used to carry is gone.

        Two applications for the same human and popup both used to slip
        through with a NULL sales_flow_id, because Postgres treats every
        NULL in a unique index as distinct — so the constraint enforced
        nothing at all. `f2a8c604b9e1` made the column NOT NULL, which is
        what turns it into a real guard.
        """
        popup_id = _insert_popup(db, tenant_a.id)
        human_id = _insert_human(db, tenant_a.id)
        try:
            with pytest.raises(IntegrityError):
                _insert_application(db, tenant_a.id, popup_id, human_id, None)
            db.rollback()
        finally:
            _cleanup(db, popup_id, human_id)
