"""A realistic tenant for the portal catalog reads: sales flows, products,
ticketing steps, buyer-form sections and fields, translations.

Every read the portal makes on the passes page (the flow listings, the
product catalog, the checkout runtime) can be measured against it at two
sizes, to show that its query count does not grow with the catalog.

``n`` scales everything: each flow type gets ``n`` flows, the popup has
``n`` tickets and ``n`` merch products, and the checkout flow's buyer form
has ``n`` sections of three fields each.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee_category.models import AttendeeCategories
from app.api.form_field.models import FormFields
from app.api.form_section.models import FormSections
from app.api.human.models import Humans
from app.api.popup.crud import popups_crud
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupCreate, PopupStatus
from app.api.product.models import Products
from app.api.sales_flow.crud import sales_flows_crud
from app.api.sales_flow.models import SalesFlows
from app.api.sales_flow.schemas import SalesFlowCreate
from app.api.tenant.models import Tenants
from app.api.ticketing_step.constants import seed_ticketing_steps_for_popup
from app.api.ticketing_step.models import TicketingSteps
from app.api.translation.models import Translations
from app.core.tenant_db import ensure_tenant_credentials


@dataclass
class CatalogTenant:
    tenant: Tenants
    human: Humans
    popup: Popups
    checkout_flow: SalesFlows
    application_flow_ids: list[uuid.UUID] = field(default_factory=list)
    direct_flow_ids: list[uuid.UUID] = field(default_factory=list)
    ticket_ids: list[uuid.UUID] = field(default_factory=list)


def _translate(
    db: Session, tenant_id: uuid.UUID, entity_type: str, entity_id, data
) -> None:
    db.add(
        Translations(
            tenant_id=tenant_id,
            entity_type=entity_type,
            entity_id=entity_id,
            language="es",
            data=data,
        )
    )


def _primary_category_id(db: Session, flow_id: uuid.UUID) -> uuid.UUID:
    return db.exec(
        select(AttendeeCategories.id).where(
            AttendeeCategories.sales_flow_id == flow_id,
            AttendeeCategories.is_primary == True,  # noqa: E712
        )
    ).one()


def _seed_steps(
    db: Session,
    popup: Popups,
    flow: SalesFlows,
    *,
    curated: list[uuid.UUID] | None = None,
) -> None:
    """The default step set; ``curated`` lists the tickets the primary
    attendee sees, the way an application flow's ticket step is set up."""
    seed_ticketing_steps_for_popup(
        db,
        popup_id=popup.id,
        tenant_id=popup.tenant_id,
        sales_flow_id=flow.id,
        flow_type=flow.type,
        commit=False,
    )
    db.flush()
    steps = db.exec(
        select(TicketingSteps).where(TicketingSteps.sales_flow_id == flow.id)
    ).all()
    for step in steps:
        _translate(
            db,
            popup.tenant_id,
            "ticketing_step",
            step.id,
            {"title": f"ES {step.title}"},
        )
        if curated is not None and step.template == "ticket-select":
            primary = _primary_category_id(db, flow.id)
            half = len(curated) // 2
            step.template_config = {
                "sections": [
                    {
                        "key": "full",
                        "label": "Full",
                        "order": 0,
                        "product_ids": [str(i) for i in curated[:half]],
                        "attendee_categories": [str(primary)],
                    },
                    {
                        "key": "week",
                        "label": "Week",
                        "order": 1,
                        "product_ids": [str(i) for i in curated[half:]],
                    },
                ]
            }
            db.add(step)


def _seed_form(db: Session, popup: Popups, flow: SalesFlows, n: int) -> None:
    for s in range(n):
        section = FormSections(
            tenant_id=popup.tenant_id,
            popup_id=popup.id,
            sales_flow_id=flow.id,
            label=f"Section {s}",
            description=f"About section {s}",
            order=s + 10,
            hidden=s == n - 1,
        )
        db.add(section)
        db.flush()
        _translate(db, popup.tenant_id, "form_section", section.id, {"label": f"S{s}"})
        for f in range(3):
            form_field = FormFields(
                tenant_id=popup.tenant_id,
                popup_id=popup.id,
                sales_flow_id=flow.id,
                section_id=section.id,
                name=f"field_{s}_{f}",
                label=f"Field {s}.{f}",
                field_type="select" if f == 2 else "text",
                options=["a", "b"] if f == 2 else None,
                required=f == 0,
                position=2 - f,
            )
            db.add(form_field)
            db.flush()
            _translate(
                db, popup.tenant_id, "form_field", form_field.id, {"label": f"C{s}.{f}"}
            )


def seed_catalog_tenant(db: Session, n: int) -> CatalogTenant:
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenants(name=f"Catalog {suffix}", slug=f"catalog-{suffix}")
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    ensure_tenant_credentials(db, tenant.id)

    human = Humans(
        tenant_id=tenant.id, email=f"catalog-{suffix}@test.com", first_name="Ana"
    )
    db.add(human)

    today = datetime.now(UTC).date()
    popup = popups_crud.create(
        db,
        PopupCreate(
            tenant_id=tenant.id,
            name=f"Gathering {suffix}",
            slug=f"gathering-{suffix}",
            status=PopupStatus.active,
            start_date=today + timedelta(days=10),
            end_date=today + timedelta(days=40),
            sale_type="application",
        ),
    )
    _translate(db, tenant.id, "popup", popup.id, {"name": "Encuentro"})

    tickets: list[Products] = []
    for i in range(n):
        ticket = Products(
            tenant_id=tenant.id,
            popup_id=popup.id,
            name=f"Pass {i}",
            slug=f"pass-{i}",
            price=Decimal(100 + 10 * (i % 4)),
            category="ticket",
            is_active=i != n - 1,
        )
        merch = Products(
            tenant_id=tenant.id,
            popup_id=popup.id,
            name=f"Shirt {i}",
            slug=f"shirt-{i}",
            price=Decimal(20),
            category="merch",
        )
        db.add_all([ticket, merch])
        db.flush()
        tickets.append(ticket)
        for product in (ticket, merch):
            _translate(
                db, tenant.id, "product", product.id, {"name": f"ES {product.name}"}
            )
    ticket_ids = [t.id for t in tickets]

    default_flow = sales_flows_crud.get_default_flow(db, popup.id)
    assert default_flow is not None
    _seed_steps(db, popup, default_flow, curated=ticket_ids)
    db.add(
        Applications(
            tenant_id=tenant.id,
            popup_id=popup.id,
            human_id=human.id,
            sales_flow_id=default_flow.id,
            status=ApplicationStatus.ACCEPTED.value,
            submitted_at=datetime.now(UTC),
        )
    )
    seeded = CatalogTenant(
        tenant=tenant,
        human=human,
        popup=popup,
        checkout_flow=default_flow,
        application_flow_ids=[default_flow.id],
        ticket_ids=ticket_ids,
    )

    for i in range(n):
        for flow_type in ("application", "direct"):
            flow = sales_flows_crud.create(
                db,
                SalesFlowCreate(
                    popup_id=popup.id,
                    type=flow_type,
                    slug=f"{flow_type}-{i}",
                    name=f"{flow_type.title()} {i}",
                    order=i + 1,
                    visibility="portal_listed",
                ),
                tenant_id=tenant.id,
                commit=False,
            )
            if flow_type == "application":
                # Every other application flow curates its tickets; the rest
                # have no price to show.
                _seed_steps(
                    db, popup, flow, curated=ticket_ids[i % 2 :] if i % 2 == 0 else None
                )
                seeded.application_flow_ids.append(flow.id)
            else:
                _seed_steps(db, popup, flow)
                seeded.direct_flow_ids.append(flow.id)
                if i == 0:
                    seeded.checkout_flow = flow
    _seed_form(db, popup, seeded.checkout_flow, n)
    db.commit()
    for obj in (human, popup, seeded.checkout_flow):
        db.refresh(obj)
    return seeded
