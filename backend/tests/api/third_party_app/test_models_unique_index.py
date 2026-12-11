"""Partial unique index tests for ThirdPartyApps.

The duplicate and revoked-name cases go through the API in
test_crud_create.py::TestCreateNameUniqueness; this file only pins that the
index is scoped per tenant.
"""

from __future__ import annotations

import uuid

from sqlmodel import Session

from app.api.tenant.models import Tenants


def _make_app(db: Session, *, tenant_id: uuid.UUID, name: str):
    from app.api.third_party_app.models import ThirdPartyApps

    app = ThirdPartyApps(
        tenant_id=tenant_id,
        name=name,
        key_hash=f"hash-{uuid.uuid4().hex}",
        prefix="prefix",
    )
    db.add(app)
    db.commit()
    db.refresh(app)
    return app


class TestPartialUniqueIndex:
    def test_same_name_different_tenant_allowed(
        self, db: Session, tenant_a: Tenants, tenant_b: Tenants
    ) -> None:
        """Same name on different tenants is allowed."""
        app_a = _make_app(db, tenant_id=tenant_a.id, name="SharedName")
        app_b = _make_app(db, tenant_id=tenant_b.id, name="SharedName")
        assert app_a.id != app_b.id
        db.delete(app_a)
        db.delete(app_b)
        db.commit()
