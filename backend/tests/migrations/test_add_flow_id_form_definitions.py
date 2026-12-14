"""Form field and base field config names are unique per flow.

The same name may repeat across flows of one popup but not within a flow.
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
            name=f"Form Flow Test Popup {popup_id.hex[:8]}",
            slug=f"form-flow-test-{popup_id.hex[:8]}",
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


def _insert_form_field(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    name: str,
    flow_id: uuid.UUID | None,
) -> None:
    db.exec(
        text(
            "INSERT INTO formfields "
            "(id, tenant_id, popup_id, name, label, field_type, sales_flow_id) "
            "VALUES (:id, :tid, :pid, :name, :name, 'text', :fid)"
        ).bindparams(
            id=uuid.uuid4(), tid=tenant_id, pid=popup_id, name=name, fid=flow_id
        )
    )
    db.commit()


def _insert_base_field_config(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    field_name: str,
    flow_id: uuid.UUID | None,
) -> None:
    db.exec(
        text(
            "INSERT INTO basefieldconfigs "
            "(id, tenant_id, popup_id, field_name, sales_flow_id) "
            "VALUES (:id, :tid, :pid, :fname, :fid)"
        ).bindparams(
            id=uuid.uuid4(), tid=tenant_id, pid=popup_id, fname=field_name, fid=flow_id
        )
    )
    db.commit()


def _cleanup(db: Session, popup_id: uuid.UUID) -> None:
    db.exec(text("DELETE FROM formfields WHERE popup_id = :id").bindparams(id=popup_id))
    db.exec(
        text("DELETE FROM basefieldconfigs WHERE popup_id = :id").bindparams(
            id=popup_id
        )
    )
    db.exec(
        text("DELETE FROM formsections WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestFormFieldsUniquenessPerFlow:
    """One field name per FLOW.

    This started as a two-tier invariant (flow tier + popup-shared tier).
    sdd/sales-flows-rediseno slice 3 (`d3f6b2a81c95`) made `sales_flow_id`
    NOT NULL, which removed the shared tier and collapsed the two partial
    indexes into one.
    """

    def test_same_name_different_flows_both_persist(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")

            _insert_form_field(db, tenant_a.id, popup_id, "shared_name", flow_a)
            # Must not raise — different flow, same name, same popup.
            _insert_form_field(db, tenant_a.id, popup_id, "shared_name", flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM formfields "
                    "WHERE popup_id = :pid AND name = 'shared_name'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)

    def test_same_name_same_flow_rejected(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_form_field(db, tenant_a.id, popup_id, "dup_name", flow_a)

            with pytest.raises(IntegrityError):
                _insert_form_field(db, tenant_a.id, popup_id, "dup_name", flow_a)
            db.rollback()
        finally:
            _cleanup(db, popup_id)


class TestBaseFieldConfigsUniquenessPerFlow:
    """One config per (flow, field_name) — see the note above."""

    def test_same_field_name_different_flows_both_persist(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")

            _insert_base_field_config(db, tenant_a.id, popup_id, "email", flow_a)
            _insert_base_field_config(db, tenant_a.id, popup_id, "email", flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM basefieldconfigs "
                    "WHERE popup_id = :pid AND field_name = 'email'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)
