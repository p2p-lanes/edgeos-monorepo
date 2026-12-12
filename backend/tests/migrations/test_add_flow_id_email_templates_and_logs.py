"""Email template uniqueness per tier (popup-shared vs flow-scoped).

A flow-scoped template only collides within its flow, popup-shared templates
still collide per popup, and login_code_human templates stay tenant-scoped.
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
            name=f"Email Flow Test Popup {popup_id.hex[:8]}",
            slug=f"email-flow-test-{popup_id.hex[:8]}",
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


def _insert_template(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    popup_id: uuid.UUID | None,
    sales_flow_id: uuid.UUID | None,
    template_type: str = "application_received",
) -> None:
    db.exec(
        text(
            "INSERT INTO email_templates "
            "(id, tenant_id, popup_id, sales_flow_id, template_type, html_content, is_active) "
            "VALUES (:id, :tid, :pid, :fid, :ttype, '<p>hi</p>', true)"
        ).bindparams(
            id=uuid.uuid4(),
            tid=tenant_id,
            pid=popup_id,
            fid=sales_flow_id,
            ttype=template_type,
        )
    )
    db.commit()


def _cleanup(db: Session, popup_id: uuid.UUID) -> None:
    db.exec(
        text("DELETE FROM email_templates WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM email_logs WHERE popup_id = :id").bindparams(id=popup_id))
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestEmailTemplateTwoTierUniqueness:
    def test_different_flows_same_type_both_persist(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            flow_b = _insert_flow(db, tenant_a.id, popup_id, slug="flow-b")

            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=flow_a)
            # Must not raise — different flow, same popup, same type.
            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=flow_b)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM email_templates "
                    "WHERE popup_id = :pid AND template_type = 'application_received'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)

    def test_same_flow_same_type_rejected(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=flow_a)

            with pytest.raises(IntegrityError):
                _insert_template(
                    db, tenant_a.id, popup_id=popup_id, sales_flow_id=flow_a
                )
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_both_popup_shared_same_type_rejected(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Legacy behavior: two NULL-flow rows for the same (popup, type) still collide."""
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=None)

            with pytest.raises(IntegrityError):
                _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=None)
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_popup_shared_and_flow_scoped_same_type_do_not_collide(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")
            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=None)
            # Must not raise — different tier (flow-scoped vs popup-shared).
            _insert_template(db, tenant_a.id, popup_id=popup_id, sales_flow_id=flow_a)

            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM email_templates "
                    "WHERE popup_id = :pid AND template_type = 'application_received'"
                ).bindparams(pid=popup_id)
            ).scalar()
            assert count == 2
        finally:
            _cleanup(db, popup_id)


# ---------------------------------------------------------------------------
# Scenario: ck_email_templates_scope requires both NULLs for login_code_human
# ---------------------------------------------------------------------------


class TestEmailTemplateScopeCheckConstraint:
    def test_flow_scoped_login_code_human_rejected(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_a = _insert_flow(db, tenant_a.id, popup_id, slug="flow-a")

            with pytest.raises(IntegrityError):
                _insert_template(
                    db,
                    tenant_a.id,
                    popup_id=None,
                    sales_flow_id=flow_a,
                    template_type="login_code_human",
                )
            db.rollback()
        finally:
            _cleanup(db, popup_id)

    def test_tenant_scoped_login_code_human_still_allowed(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            # Both NULL — unchanged legacy tenant scope, must not raise.
            _insert_template(
                db,
                tenant_a.id,
                popup_id=None,
                sales_flow_id=None,
                template_type="login_code_human",
            )
            count = db.exec(
                text(
                    "SELECT COUNT(*) FROM email_templates "
                    "WHERE tenant_id = :tid AND template_type = 'login_code_human'"
                ).bindparams(tid=tenant_a.id)
            ).scalar()
            assert count >= 1
        finally:
            # A failed INSERT leaves the transaction aborted, and then the
            # cleanup below is the only error pytest reports — the constraint
            # that actually broke never reaches the output.
            db.rollback()
            db.exec(
                text(
                    "DELETE FROM email_templates "
                    "WHERE tenant_id = :tid AND template_type = 'login_code_human'"
                ).bindparams(tid=tenant_a.id)
            )
            db.commit()
            _cleanup(db, popup_id)
