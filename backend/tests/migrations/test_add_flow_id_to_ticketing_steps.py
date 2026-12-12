"""Only one enabled patron-preset ticketing step per flow.

Different flows may each have one, and disabled steps never collide.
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
            name=f"Ticketing Step Flow Test Popup {popup_id.hex[:8]}",
            slug=f"ticketing-step-flow-test-{popup_id.hex[:8]}",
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


def _insert_patron_step(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    sales_flow_id: uuid.UUID | None,
    *,
    is_enabled: bool = True,
) -> None:
    db.exec(
        text(
            "INSERT INTO ticketingsteps "
            "(id, tenant_id, popup_id, sales_flow_id, step_type, title, "
            "template, is_enabled) "
            "VALUES (:id, :tid, :pid, :fid, 'patron', 'Patron', "
            "'patron-preset', :enabled)"
        ).bindparams(
            id=uuid.uuid4(),
            tid=tenant_id,
            pid=popup_id,
            fid=sales_flow_id,
            enabled=is_enabled,
        )
    )
    db.commit()


def _cleanup(db: Session, popup_id: uuid.UUID) -> None:
    db.exec(
        text("DELETE FROM ticketingsteps WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestPatronPresetUniquenessPerFlow:
    """One enabled patron-preset step per FLOW.

    This started as a two-tier invariant (flow tier + popup-shared tier).
    sdd/sales-flows-rediseno slice 2 (`c5a71e3f8b24`) made `sales_flow_id`
    NOT NULL, which removed the shared tier and collapsed the two partial
    indexes into one.
    """

    def test_different_flows_both_persist(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")

            _insert_patron_step(db, tenant_a.id, popup_id, flow_a)
            # Must not raise — different flow, same popup.
            _insert_patron_step(db, tenant_a.id, popup_id, flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM ticketingsteps "
                    "WHERE popup_id = :pid AND template = 'patron-preset'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)

    def test_same_flow_rejected(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_patron_step(db, tenant_a.id, popup_id, flow_a)

            with pytest.raises(IntegrityError):
                _insert_patron_step(db, tenant_a.id, popup_id, flow_a)
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_disabled_rows_never_collide(self, db: Session, tenant_a: Tenants) -> None:
        """A disabled patron-preset row sits outside the partial index, so it
        never collides — even twice within the same flow."""
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_patron_step(db, tenant_a.id, popup_id, flow_a, is_enabled=False)
            # Must not raise — the first row is disabled, outside the index.
            _insert_patron_step(db, tenant_a.id, popup_id, flow_a, is_enabled=False)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM ticketingsteps "
                    "WHERE popup_id = :pid AND template = 'patron-preset'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)
