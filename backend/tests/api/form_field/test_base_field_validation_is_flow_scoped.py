"""Required base fields are judged against the flow the form was shown for.

Base field configs belong to one sales flow, the same as custom fields, but
`validate_base_fields` looked them up by popup: a base field marked required
in one flow blocked submissions in every other flow of the gathering, even
though their forms never showed it.

Scenarios:
- A base field required only in flow A does not block a submission in B,
  through the portal endpoint and through the validator.
- It still blocks a submission in flow A.
- A field the flow's form does not show (hidden section, or turned off by
  the flow's configuration) is not required, matching the form schema.
- Without a flow the popup-wide behaviour is unchanged, for callers that
  have none.
- Joining through a group is judged against the group's flow, the one the
  application is stamped with, not the popup's default flow.
"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.base_field_config.models import BaseFieldConfigs
from app.api.form_field.crud import form_fields_crud
from app.api.form_section.models import FormSections
from app.api.group.models import Groups
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.sales_flow.models import SalesFlows
from app.api.shared.enums import SaleType
from app.api.tenant.models import Tenants
from app.core.security import create_access_token


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_popup(db: Session, tenant: Tenants) -> Popups:
    popup = Popups(
        tenant_id=tenant.id,
        name=f"Base Scope {uuid.uuid4().hex[:6]}",
        slug=f"base-scope-{uuid.uuid4().hex[:8]}",
        sale_type=SaleType.application.value,
        status="active",
        currency="USD",
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    return popup


def _make_flow(db: Session, popup_id: uuid.UUID, tenant_id: uuid.UUID) -> SalesFlows:
    slug = f"flow-{uuid.uuid4().hex[:8]}"
    flow = SalesFlows(
        tenant_id=tenant_id,
        popup_id=popup_id,
        type="application",
        slug=slug,
        name=slug,
    )
    db.add(flow)
    db.commit()
    db.refresh(flow)
    return flow


def _make_required_base_field(
    db: Session,
    flow: SalesFlows,
    *,
    field_name: str,
    label: str,
    hidden_section: bool = False,
) -> BaseFieldConfigs:
    section = FormSections(
        tenant_id=flow.tenant_id,
        popup_id=flow.popup_id,
        sales_flow_id=flow.id,
        label=f"Section {field_name}",
        order=0,
        kind="standard",
        hidden=hidden_section,
    )
    db.add(section)
    db.commit()
    db.refresh(section)

    config = BaseFieldConfigs(
        tenant_id=flow.tenant_id,
        popup_id=flow.popup_id,
        sales_flow_id=flow.id,
        section_id=section.id,
        field_name=field_name,
        label=label,
        required=True,
        position=0,
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    return config


class TestValidatorIsFlowScoped:
    def test_another_flows_required_base_field_does_not_block(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a)
        flow_a = _make_flow(db, popup.id, tenant_a.id)
        flow_b = _make_flow(db, popup.id, tenant_a.id)
        _make_required_base_field(db, flow_a, field_name="telegram", label="Telegram A")

        is_valid, errors = form_fields_crud.validate_base_fields(
            db, popup.id, {}, None, sales_flow_id=flow_b.id
        )

        assert is_valid, errors

    def test_this_flows_required_base_field_still_blocks(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a)
        flow_a = _make_flow(db, popup.id, tenant_a.id)
        _make_flow(db, popup.id, tenant_a.id)
        _make_required_base_field(db, flow_a, field_name="telegram", label="Telegram A")

        is_valid, errors = form_fields_crud.validate_base_fields(
            db, popup.id, {}, None, sales_flow_id=flow_a.id
        )

        assert not is_valid
        assert any("Telegram A" in error for error in errors)

    def test_field_in_hidden_section_of_the_flow_is_not_required(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a)
        flow_a = _make_flow(db, popup.id, tenant_a.id)
        _make_required_base_field(
            db,
            flow_a,
            field_name="telegram",
            label="Telegram A",
            hidden_section=True,
        )

        is_valid, errors = form_fields_crud.validate_base_fields(
            db, popup.id, {}, None, sales_flow_id=flow_a.id
        )

        assert is_valid, errors

    def test_field_the_flow_turned_off_is_not_required(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """The form schema drops scholarship fields when the flow does not
        allow scholarships; validation must not demand them either."""
        popup = _make_popup(db, tenant_a)
        flow_a = _make_flow(db, popup.id, tenant_a.id)
        flow_a.allows_scholarship = False
        db.add(flow_a)
        db.commit()
        _make_required_base_field(
            db,
            flow_a,
            field_name="scholarship_request",
            label="Scholarship A",
        )

        schema = form_fields_crud.build_schema_for_flow(db, popup.id, flow_a.id)
        assert "scholarship_request" not in schema["base_fields"]

        is_valid, errors = form_fields_crud.validate_base_fields(
            db, popup.id, {}, None, sales_flow_id=flow_a.id
        )

        assert is_valid, errors

    def test_without_a_flow_the_whole_popup_is_still_checked(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Callers with no flow keep the behaviour they had."""
        popup = _make_popup(db, tenant_a)
        flow_a = _make_flow(db, popup.id, tenant_a.id)
        _make_required_base_field(db, flow_a, field_name="telegram", label="Telegram A")

        is_valid, errors = form_fields_crud.validate_base_fields(db, popup.id, {}, None)

        assert not is_valid
        assert any("Telegram A" in error for error in errors)


class TestPortalSubmissionIsFlowScoped:
    """End to end through `POST /applications/my`."""

    def _setup(
        self,
        client: TestClient,
        db: Session,
        tenant: Tenants,
        admin_token: str,
    ) -> tuple[str, SalesFlows, SalesFlows, str]:
        resp = client.post(
            "/api/v1/popups",
            headers=_headers(admin_token),
            json={"name": f"Base Scope API {uuid.uuid4().hex[:8]}"},
        )
        assert resp.status_code == 201, resp.text
        popup_id = resp.json()["id"]

        flow_a = _make_flow(db, uuid.UUID(popup_id), tenant.id)
        flow_b = _make_flow(db, uuid.UUID(popup_id), tenant.id)
        _make_required_base_field(db, flow_a, field_name="telegram", label="Telegram A")

        human = Humans(
            tenant_id=tenant.id,
            email=f"base-scope-{uuid.uuid4().hex[:8]}@test.com",
            first_name="Pat",
            last_name="Doe",
        )
        db.add(human)
        db.commit()
        token = create_access_token(subject=human.id, token_type="human")
        return popup_id, flow_a, flow_b, token

    def _submit(self, client: TestClient, token: str, popup_id: str, flow: SalesFlows):
        return client.post(
            "/api/v1/applications/my",
            headers=_headers(token),
            json={
                "popup_id": popup_id,
                "first_name": "Pat",
                "last_name": "Doe",
                "status": "in review",
                "sales_flow_id": str(flow.id),
            },
        )

    def test_field_required_only_in_flow_a_does_not_block_flow_b(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup_id, _flow_a, flow_b, token = self._setup(
            client, db, tenant_a, admin_token_tenant_a
        )

        resp = self._submit(client, token, popup_id, flow_b)

        assert resp.status_code == 201, resp.text

    def test_field_required_in_flow_a_still_blocks_flow_a(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        popup_id, flow_a, _flow_b, token = self._setup(
            client, db, tenant_a, admin_token_tenant_a
        )

        resp = self._submit(client, token, popup_id, flow_a)

        assert resp.status_code == 400, resp.text
        assert any("Telegram A" in error for error in resp.json()["detail"]["errors"])


class TestGroupSubmissionUsesTheGroupsFlow:
    """A group decides the flow its members apply through, so its form is
    the one their submission must satisfy."""

    def test_required_field_of_the_groups_flow_blocks(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        resp = client.post(
            "/api/v1/popups",
            headers=_headers(admin_token_tenant_a),
            json={"name": f"Base Scope Group {uuid.uuid4().hex[:8]}"},
        )
        assert resp.status_code == 201, resp.text
        popup_id = uuid.UUID(resp.json()["id"])

        group_flow = _make_flow(db, popup_id, tenant_a.id)
        _make_required_base_field(
            db, group_flow, field_name="telegram", label="Telegram G"
        )
        group = Groups(
            tenant_id=tenant_a.id,
            popup_id=popup_id,
            sales_flow_id=group_flow.id,
            name="Group G",
            slug=f"group-{uuid.uuid4().hex[:8]}",
        )
        db.add(group)
        human = Humans(
            tenant_id=tenant_a.id,
            email=f"base-scope-{uuid.uuid4().hex[:8]}@test.com",
            first_name="Pat",
            last_name="Doe",
        )
        db.add(human)
        db.commit()
        token = create_access_token(subject=human.id, token_type="human")

        resp = client.post(
            "/api/v1/applications/my",
            headers=_headers(token),
            json={
                "popup_id": str(popup_id),
                "first_name": "Pat",
                "last_name": "Doe",
                "status": "in review",
                "group_id": str(group.id),
            },
        )

        assert resp.status_code == 400, resp.text
        assert any("Telegram G" in error for error in resp.json()["detail"]["errors"])
