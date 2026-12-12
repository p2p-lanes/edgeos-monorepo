"""Task 5.0 — auto-provision a default sales_flow on popup creation.

New popups receive a compatibility fallback for legacy requests that omit a
flow. The slice-2 backfill added the same fallback to popups that existed
before it ran. This mirrors `PopupsCRUD.create`'s existing
`AttendeeCategoriesCRUD.seed_main_for_flow` auto-provisioning pattern:
same transaction, no commit inside the seed helper, caller owns the
transaction boundary.

Design D1: every Class B (inheritable override) column stays NULL so the
popup row remains the single source of truth.

The default flow is named for what it does ("Attendee" for applications,
"Checkout" for direct sales), never "Default": the portal prints the name on
the door card beside organiser-chosen names like Volunteers or Scholarship.
The name comes from the flow's own `type`, not the popup's `sale_type`.
"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.attendee_category.models import AttendeeCategories
from app.api.sales_flow.crud import default_flow_name
from app.api.sales_flow.models import SalesFlows


class TestPopupCreateProvisionsDefaultFlow:
    def test_create_popup_provisions_exactly_one_default_flow(
        self,
        client: TestClient,
        admin_token_tenant_a: str,
        db: Session,
    ) -> None:
        unique = uuid.uuid4().hex[:8]
        resp = client.post(
            "/api/v1/popups",
            headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
            json={"name": f"Provisioning Test {unique}", "sale_type": "direct"},
        )
        assert resp.status_code == 201, resp.text
        popup_id = uuid.UUID(resp.json()["id"])

        flows = db.exec(select(SalesFlows).where(SalesFlows.popup_id == popup_id)).all()
        assert len(flows) == 1

        flow = flows[0]
        assert flow.is_default is True
        assert flow.type == "direct"
        assert flow.slug == "checkout"
        assert flow.name == "Checkout"
        assert flow.visibility == "direct_url_only"
        assert flow.reviewers_mode == "inherit"

        main = db.exec(
            select(AttendeeCategories).where(
                AttendeeCategories.sales_flow_id == flow.id,
                AttendeeCategories.is_primary == True,  # noqa: E712
                AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
            )
        ).one()
        assert main.key == "main"
        assert main.popup_id == popup_id

        # The flow takes its own copy of the popup's channel configuration
        # (slice 7), so it starts offering exactly what the popup offered and
        # diverges from there rather than reading through.
        from app.api.popup.models import Popups

        popup = db.get(Popups, popup_id)
        assert flow.allows_coupons == popup.allows_coupons

        # But only the settings this kind of door can read. Nobody applies
        # through a direct sale, so an application layout and a scholarship
        # toggle are not "inherited as false" — they are undecided, and the
        # column says so (docs/sales-flows-templates.md, slice 1).
        assert flow.application_layout is None
        assert flow.allows_scholarship is None

    def test_create_popup_default_flow_type_mirrors_sale_type_application(
        self,
        client: TestClient,
        admin_token_tenant_a: str,
        db: Session,
    ) -> None:
        """Triangulation: default flow `type` tracks whichever sale_type the
        popup was created with — not hardcoded to one value."""
        unique = uuid.uuid4().hex[:8]
        resp = client.post(
            "/api/v1/popups",
            headers={"Authorization": f"Bearer {admin_token_tenant_a}"},
            json={
                "name": f"Provisioning Test App {unique}",
                "sale_type": "application",
            },
        )
        assert resp.status_code == 201, resp.text
        popup_id = uuid.UUID(resp.json()["id"])

        flow = db.exec(select(SalesFlows).where(SalesFlows.popup_id == popup_id)).one()
        assert flow.type == "application"
        assert flow.slug == "attendee"
        assert flow.name == "Attendee"
        assert flow.visibility == "portal_listed"


def test_an_unknown_flow_type_still_gets_a_name_a_buyer_can_read() -> None:
    """A default flow is never an upsale today. If one ever is, it should not
    go back to naming the schema."""
    assert default_flow_name("upsale") == "Checkout"
    assert default_flow_name("something-new") == "Checkout"
