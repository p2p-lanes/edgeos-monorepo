"""Sales flows store an optional restriction rule as JSONB, NULL by default."""

import json
import uuid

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
            name=f"Restriction Rule Test Popup {popup_id.hex[:8]}",
            slug=f"restriction-rule-test-{popup_id.hex[:8]}",
        )
    )
    db.commit()
    return popup_id


def _insert_flow(
    db: Session,
    tenant_id: uuid.UUID,
    popup_id: uuid.UUID,
    *,
    restriction_rule: dict | None = None,
) -> uuid.UUID:
    flow_id = uuid.uuid4()
    db.exec(
        text(
            "INSERT INTO sales_flows "
            "(id, tenant_id, popup_id, type, slug, name, visibility, "
            'is_default, "order", reviewers_mode, identity_mode, restriction_rule) '
            "VALUES (:id, :tid, :pid, 'direct', :slug, 'Flow', "
            "'portal_listed', false, 0, 'inherit', 'portal_auth', "
            "CAST(:rule AS jsonb))"
        ).bindparams(
            id=flow_id,
            tid=tenant_id,
            pid=popup_id,
            slug=f"flow-{flow_id.hex[:8]}",
            rule=json.dumps(restriction_rule) if restriction_rule is not None else None,
        )
    )
    db.commit()
    return flow_id


def _cleanup(db: Session, popup_id: uuid.UUID) -> None:
    db.exec(
        text("DELETE FROM sales_flows WHERE popup_id = :id").bindparams(id=popup_id)
    )
    db.exec(text("DELETE FROM popups WHERE id = :id").bindparams(id=popup_id))
    db.commit()


class TestRestrictionRuleColumn:
    def test_column_defaults_to_null(self, db: Session, tenant_a: Tenants) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            flow_id = _insert_flow(db, tenant_a.id, popup_id)
            resolved = db.exec(
                text(
                    "SELECT restriction_rule FROM sales_flows WHERE id = :id"
                ).bindparams(id=flow_id)
            ).scalar()
            assert resolved is None
        finally:
            _cleanup(db, popup_id)

    def test_column_stores_and_reads_back_predicate_tree(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup_id = _insert_popup(db, tenant_a.id)
        try:
            rule = {
                "all_of": [
                    {
                        "kind": "has_product",
                        "scope": "product",
                        "value": str(uuid.uuid4()),
                    }
                ]
            }
            flow_id = _insert_flow(db, tenant_a.id, popup_id, restriction_rule=rule)
            resolved = db.exec(
                text(
                    "SELECT restriction_rule FROM sales_flows WHERE id = :id"
                ).bindparams(id=flow_id)
            ).scalar()
            assert resolved == rule
        finally:
            _cleanup(db, popup_id)
