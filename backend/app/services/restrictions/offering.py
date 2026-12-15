"""What a sales flow offers, derived from its own ticketing steps.

Design: sdd/sales-flows-rediseno slice 4 — a product is purchasable through
a flow only if that flow's checkout offers it. The offer already exists in
the steps, so it is read from there rather than mirrored into a second
table that would have to be kept in sync.

Each enabled step contributes:

- nothing, when it has no `product_category` (confirm, buyer, content-only
  steps sell nothing);
- the product ids listed in its `template_config.sections[].product_ids`,
  when the step curates its sections. `ticketSections.ts::buildSectionGroups`
  renders ONLY the listed products, so curation is a restriction and this
  mirrors it;
- otherwise every active product of the step's `product_category`, matching
  `useStepProductResolver`'s category filter and the no-sections fallback;
- the shadow products of the rooms an `accommodation-booking` step offers,
  which no `product_category` can reach; see `flows_offered_product_ids`.

This closes a gap the original considerations doc flagged and slice 12 left
open: section curation was frontend-only, so a direct POST could buy a
product the flow never displayed. Enforcement now matches what the buyer
was actually offered.

Deleted steps and disabled steps offer nothing, so disabling a step also
stops its products being purchasable through that flow — the same thing the
buyer sees.
"""

import uuid
from typing import Any

from sqlmodel import Session, col, select


def _curated_product_ids(template_config: Any) -> set[uuid.UUID]:
    """Product ids explicitly listed on a step's sections.

    Returns an empty set when the step has no usable curation, which the
    caller reads as "this step offers its whole category". Malformed config
    degrades the same way: a broken section list must not silently narrow
    what a buyer can pay for, because the step still renders the category
    fallback.
    """
    if not isinstance(template_config, dict):
        return set()

    sections = template_config.get("sections")
    if not isinstance(sections, list):
        return set()

    ids: set[uuid.UUID] = set()
    for section in sections:
        if not isinstance(section, dict):
            continue
        raw_ids = section.get("product_ids")
        if not isinstance(raw_ids, list):
            continue
        for raw in raw_ids:
            try:
                ids.add(uuid.UUID(str(raw)))
            except (ValueError, AttributeError, TypeError):
                continue
    return ids


def _section_recipient_category_ids(section: Any) -> set[uuid.UUID] | None:
    """Return one section's role constraint; ``None`` means unrestricted."""
    if not isinstance(section, dict):
        return None
    raw_ids = section.get("attendee_categories")
    if raw_ids is None or not isinstance(raw_ids, list):
        return None
    category_ids: set[uuid.UUID] = set()
    for raw in raw_ids:
        try:
            category_ids.add(uuid.UUID(str(raw)))
        except (ValueError, AttributeError, TypeError):
            continue
    return category_ids


def _merge_recipient_categories(
    result: dict[uuid.UUID, set[uuid.UUID] | None],
    product_id: uuid.UUID,
    category_ids: set[uuid.UUID] | None,
) -> None:
    """Merge matching sections; any unrestricted match makes the product open."""
    if product_id not in result:
        result[product_id] = category_ids
    elif result[product_id] is None or category_ids is None:
        result[product_id] = None
    else:
        result[product_id] |= category_ids


def _active_products_by_category(
    session: Session, popup_id: uuid.UUID
) -> list[tuple[uuid.UUID, str]]:
    """Active popup products as ``(id, lowercased category)`` pairs."""
    from app.api.product.models import Products

    rows = session.exec(
        select(Products.id, Products.category).where(
            Products.popup_id == popup_id,
            Products.is_active == True,  # noqa: E712
            Products.deleted_at.is_(None),  # type: ignore[attr-defined]
        )
    ).all()
    return [(product_id, category.lower()) for product_id, category in rows if category]


def _active_product_ids_for_categories(
    session: Session, popup_id: uuid.UUID, categories: set[str]
) -> set[uuid.UUID]:
    """Return active popup products whose category is in ``categories``."""
    if not categories:
        return set()
    return {
        product_id
        for product_id, category in _active_products_by_category(session, popup_id)
        if category in categories
    }


def flow_offered_product_ids(
    session: Session, flow_id: uuid.UUID, popup_id: uuid.UUID
) -> set[uuid.UUID]:
    """Every product id this flow's enabled steps offer."""
    return flows_offered_product_ids(session, popup_id, [flow_id])[flow_id]


def offered_among(
    session: Session,
    flow: Any,
    products: list[Any],
    *,
    enabled_steps: list[Any] | None = None,
) -> set[uuid.UUID]:
    """Which of ``products`` (loaded ``Products`` rows) ``flow`` offers.

    The same answer as intersecting their ids with
    ``flow_offered_product_ids``, but the category rule is checked on the rows
    in hand instead of reading every active product of the popup again.
    ``enabled_steps``, when the caller already loaded them, are the flow's
    enabled ticketing steps.
    """
    if not products:
        return set()
    category_products = [
        (product.id, product.category.lower())
        for product in products
        if product.popup_id == flow.popup_id
        and product.is_active
        and product.deleted_at is None
        and product.category
    ]
    offered = flows_offered_product_ids(
        session,
        flow.popup_id,
        [flow.id],
        steps_by_flow=None if enabled_steps is None else {flow.id: enabled_steps},
        category_products=category_products,
    )[flow.id]
    return {product.id for product in products} & offered


def enabled_steps_by_flow(
    session: Session, flow_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[Any]]:
    """The enabled ticketing steps of each flow, read in one query."""
    from app.api.ticketing_step.models import TicketingSteps

    by_flow: dict[uuid.UUID, list[Any]] = {flow_id: [] for flow_id in flow_ids}
    if not flow_ids:
        return by_flow
    steps = session.exec(
        select(TicketingSteps).where(
            col(TicketingSteps.sales_flow_id).in_(flow_ids),
            TicketingSteps.is_enabled == True,  # noqa: E712
        )
    ).all()
    for step in steps:
        by_flow[step.sales_flow_id].append(step)
    return by_flow


def flows_offered_product_ids(
    session: Session,
    popup_id: uuid.UUID,
    flow_ids: list[uuid.UUID],
    *,
    steps_by_flow: dict[uuid.UUID, list[Any]] | None = None,
    category_products: list[tuple[uuid.UUID, str]] | None = None,
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """What each of a popup's flows offers, without a query per flow.

    Same rules as ``flow_offered_product_ids`` (which delegates here), read
    with at most one query per table whatever the number of flows.
    ``steps_by_flow`` lets a caller that already loaded the enabled steps
    (see ``enabled_steps_by_flow``) pass them in. ``category_products``
    likewise stands in for ``_active_products_by_category``; a caller that
    passes only some products gets an answer that is exact for those.
    """
    from app.api.accommodation.constants import ACCOMMODATION_STEP_TEMPLATE
    from app.api.accommodation.payments import offer_from_step

    if steps_by_flow is None:
        steps_by_flow = enabled_steps_by_flow(session, flow_ids)

    offered: dict[uuid.UUID, set[uuid.UUID]] = {}
    open_categories: dict[uuid.UUID, set[str]] = {}
    accommodation_offers: dict[uuid.UUID, Any] = {}

    for flow_id in flow_ids:
        steps = steps_by_flow.get(flow_id, [])
        offered[flow_id] = set()
        open_categories[flow_id] = set()
        for step in steps:
            if not step.product_category:
                continue
            curated = _curated_product_ids(step.template_config)
            if curated:
                offered[flow_id] |= curated
            else:
                open_categories[flow_id].add(step.product_category.lower())
        accommodation_step = next(
            (s for s in steps if s.template == ACCOMMODATION_STEP_TEMPLATE), None
        )
        if accommodation_step is not None:
            offer = offer_from_step(accommodation_step)
            if offer.enabled:
                accommodation_offers[flow_id] = offer

    all_categories = set().union(*open_categories.values())
    if all_categories:
        if category_products is None:
            category_products = _active_products_by_category(session, popup_id)
        for flow_id, categories in open_categories.items():
            offered[flow_id] |= {
                product_id
                for product_id, category in category_products
                if category in categories
            }

    if accommodation_offers:
        # The category loop cannot see these rooms. An
        # ``accommodation-booking`` step has no ``product_category`` (the
        # template is content-only in the backoffice), yet the rooms it sells
        # are ordinary ``Products`` rows behind the scenes
        # (``category="housing"``, ``managed_by="accommodation"``). Without
        # this, every booking through such a flow was refused with
        # ``product_not_in_flow``. The offer is parsed by the same
        # ``offer_from_step`` the checkout reads, so what this calls offered
        # cannot drift from what the step displays, property subset included.
        from app.api.accommodation.crud import accommodations_crud

        # One read of every room the checkout can show; each flow's
        # property subset is applied below, as ``find_by_popup`` would.
        rooms = accommodations_crud.find_by_popup(session, popup_id, checkout_only=True)
        for flow_id, offer in accommodation_offers.items():
            property_ids = set(offer.property_ids)
            offered[flow_id] |= {
                room.product_id
                for room in rooms
                if room.product_id is not None
                and (not property_ids or room.property_id in property_ids)
            }

    return offered


def flow_product_recipient_category_ids(
    session: Session, flow_id: uuid.UUID, popup_id: uuid.UUID
) -> dict[uuid.UUID, set[uuid.UUID] | None]:
    """Map ticket products to exact flow-role constraints from ticket sections.

    ``None`` means unrestricted. Explicit lists constrain, including an empty
    list which permits no recipient role. An uncurated enabled ``ticket-select``
    retains its product-category fallback and leaves those products unrestricted.
    """
    from app.api.ticketing_step.models import TicketingSteps

    steps = list(
        session.exec(
            select(TicketingSteps).where(
                TicketingSteps.sales_flow_id == flow_id,
                TicketingSteps.popup_id == popup_id,
                TicketingSteps.is_enabled == True,  # noqa: E712
                TicketingSteps.template == "ticket-select",
            )
        ).all()
    )
    result: dict[uuid.UUID, set[uuid.UUID] | None] = {}
    open_categories: set[str] = set()

    for step in steps:
        curated = _curated_product_ids(step.template_config)
        if curated:
            sections = (
                step.template_config.get("sections")
                if isinstance(step.template_config, dict)
                else []
            )
            for section in sections or []:
                if not isinstance(section, dict):
                    continue
                section_product_ids = _curated_product_ids({"sections": [section]})
                category_ids = _section_recipient_category_ids(section)
                for product_id in section_product_ids:
                    _merge_recipient_categories(result, product_id, category_ids)
        elif step.product_category:
            open_categories.add(step.product_category.lower())

    for product_id in _active_product_ids_for_categories(
        session, popup_id, open_categories
    ):
        _merge_recipient_categories(result, product_id, None)

    return result
