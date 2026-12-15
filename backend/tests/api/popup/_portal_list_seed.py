"""A realistic tenant for the portal popup list: its own tenant, so the list is
not capped or polluted by popups other tests leave in the shared database.

Half the popups are open, half ended (stored as ended, or active and past
their last day). The human reaches each ended popup through a different rung
of the access ladder, cycling through ``LADDER`` so every rung is present
whatever the count.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.human.models import Humans
from app.api.popup.crud import popups_crud
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupCreate, PopupStatus
from app.api.product.models import Products
from app.api.sales_flow.crud import sales_flows_crud
from app.api.sales_flow.models import SalesFlows
from app.api.tenant.models import Tenants
from app.api.translation.models import Translations
from app.core.tenant_db import ensure_tenant_credentials

# How the human relates to an ended popup, and whether that grants access.
LADDER: dict[str, bool] = {
    "accepted": True,
    "accepted_and_rejected": True,
    "in_review_with_ticket": True,
    "rejected_with_ticket": True,
    "ticket_only": True,
    "in_review": False,
    "rejected_then_in_review": False,
    "submitted": False,
    "rejected": False,
    "draft_application": False,
    "revoked_ticket": False,
    "non_ticket_product": False,
    "someone_elses_ticket": False,
    "none": False,
}


@dataclass
class PortalTenant:
    tenant: Tenants
    human: Humans
    other_human: Humans
    open_ids: list[uuid.UUID] = field(default_factory=list)
    ended_rungs: dict[uuid.UUID, str] = field(default_factory=dict)
    hidden_ids: list[uuid.UUID] = field(default_factory=list)


def _application(
    db: Session,
    popup: Popups,
    human: Humans,
    status: str,
    *,
    minutes_ago: int = 0,
    flow_slug: str | None = None,
) -> None:
    if flow_slug is None:
        flow_id = sales_flows_crud.get_default_flow(db, popup.id).id
    else:
        flow_id = db.exec(
            select(SalesFlows.id).where(
                SalesFlows.popup_id == popup.id, SalesFlows.slug == flow_slug
            )
        ).one()
    db.add(
        Applications(
            tenant_id=popup.tenant_id,
            popup_id=popup.id,
            human_id=human.id,
            sales_flow_id=flow_id,
            status=status,
            submitted_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        )
    )


def _ticket(
    db: Session,
    popup: Popups,
    human: Humans,
    product: Products,
    *,
    category: str = "ticket",
    revoked: bool = False,
) -> None:
    attendee = Attendees(
        tenant_id=popup.tenant_id,
        popup_id=popup.id,
        human_id=human.id,
        name="Seed attendee",
    )
    db.add(attendee)
    db.flush()
    db.add(
        AttendeeProducts(
            tenant_id=popup.tenant_id,
            attendee_id=attendee.id,
            product_id=product.id,
            check_in_code=uuid.uuid4().hex[:10],
            product_category_snapshot=category,
            revoked_at=datetime.now(UTC) if revoked else None,
        )
    )


def _relate(
    db: Session,
    popup: Popups,
    rung: str,
    human: Humans,
    other: Humans,
    ticket: Products,
    merch: Products,
) -> None:
    if rung == "accepted":
        _application(db, popup, human, ApplicationStatus.ACCEPTED.value)
    elif rung == "accepted_and_rejected":
        # The newer application is rejected: accepted still wins.
        _application(db, popup, human, ApplicationStatus.ACCEPTED.value, minutes_ago=60)
        _application(
            db,
            popup,
            human,
            ApplicationStatus.REJECTED.value,
            flow_slug="volunteers",
        )
    elif rung == "in_review_with_ticket":
        _application(db, popup, human, ApplicationStatus.IN_REVIEW.value)
        _ticket(db, popup, human, ticket)
    elif rung == "rejected_with_ticket":
        _application(db, popup, human, ApplicationStatus.REJECTED.value)
        _ticket(db, popup, human, ticket)
    elif rung == "ticket_only":
        _ticket(db, popup, human, ticket)
    elif rung == "rejected_then_in_review":
        # The newer of two pending/denied applications speaks for the human.
        _application(db, popup, human, ApplicationStatus.REJECTED.value, minutes_ago=60)
        _application(
            db,
            popup,
            human,
            ApplicationStatus.IN_REVIEW.value,
            flow_slug="volunteers",
        )
    elif rung == "in_review":
        _application(db, popup, human, ApplicationStatus.IN_REVIEW.value)
    elif rung == "submitted":
        _application(db, popup, human, "submitted")
    elif rung == "rejected":
        _application(db, popup, human, ApplicationStatus.REJECTED.value)
    elif rung == "draft_application":
        _application(db, popup, human, ApplicationStatus.DRAFT.value)
    elif rung == "revoked_ticket":
        _ticket(db, popup, human, ticket, revoked=True)
    elif rung == "non_ticket_product":
        _ticket(db, popup, human, merch, category="merch")
    elif rung == "someone_elses_ticket":
        _application(db, popup, other, ApplicationStatus.ACCEPTED.value)
        _ticket(db, popup, other, ticket)
    elif rung != "none":
        raise AssertionError(f"unknown rung {rung}")


def seed_portal_tenant(
    db: Session, n_popups: int, *, translations: bool = True
) -> PortalTenant:
    """A tenant with ``n_popups`` portal popups (plus one draft and one hidden)."""
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenants(name=f"Portal list {suffix}", slug=f"portal-list-{suffix}")
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    ensure_tenant_credentials(db, tenant.id)

    human = Humans(tenant_id=tenant.id, email=f"portal-list-{suffix}@test.com")
    other = Humans(tenant_id=tenant.id, email=f"portal-list-o-{suffix}@test.com")
    db.add_all([human, other])
    db.commit()
    db.refresh(human)
    db.refresh(other)
    seeded = PortalTenant(tenant=tenant, human=human, other_human=other)

    today = datetime.now(UTC).date()
    rungs = list(LADDER)
    n_ended = n_popups // 2
    for i in range(n_popups + 2):
        ended_index = i - (n_popups - n_ended)
        status = PopupStatus.active
        end: date | None = today + timedelta(days=30 + i)
        visible = True
        if i == n_popups:
            status = PopupStatus.draft
        elif i == n_popups + 1:
            visible = False
        elif ended_index >= 0:
            # Alternate stored-ended and active-but-past-its-last-day.
            if ended_index % 2 == 0:
                status = PopupStatus.ended
            end = today - timedelta(days=10 + i)
        elif i == 0:
            # An open gathering on its last day: whether it is over depends
            # on its timezone.
            end = today
        popup = popups_crud.create(
            db,
            PopupCreate(
                tenant_id=tenant.id,
                name=f"Gathering {i} {suffix}",
                tagline=f"Tagline {i}",
                slug=f"g-{i}-{suffix}",
                status=status,
                visible_in_portal=visible,
                start_date=(end or today) - timedelta(days=7),
                end_date=end,
                sale_type="direct" if i % 3 == 1 else "application",
            ),
        )
        ticket = Products(
            tenant_id=tenant.id,
            popup_id=popup.id,
            name="Ticket",
            slug=f"ticket-{i}-{suffix}",
            price=Decimal("100.00"),
            category="ticket",
        )
        merch = Products(
            tenant_id=tenant.id,
            popup_id=popup.id,
            name="Shirt",
            slug=f"shirt-{i}-{suffix}",
            price=Decimal("20.00"),
            category="merch",
        )
        # A second door, so humans can hold one application per flow.
        volunteers = SalesFlows(
            tenant_id=tenant.id, popup_id=popup.id, slug="volunteers", name="Volunteers"
        )
        db.add_all([ticket, merch, volunteers])
        if translations:
            db.add(
                Translations(
                    tenant_id=tenant.id,
                    entity_type="popup",
                    entity_id=popup.id,
                    language="es",
                    data={"name": f"Encuentro {i}", "tagline": f"Lema {i}"},
                )
            )
        db.flush()

        if status == PopupStatus.draft:
            pass
        elif not visible:
            seeded.hidden_ids.append(popup.id)
        elif ended_index >= 0:
            rung = rungs[ended_index % len(rungs)]
            _relate(db, popup, rung, human, other, ticket, merch)
            seeded.ended_rungs[popup.id] = rung
        else:
            seeded.open_ids.append(popup.id)
            if i % 2 == 0:
                _application(db, popup, human, ApplicationStatus.ACCEPTED.value)
        db.commit()
    return seeded
