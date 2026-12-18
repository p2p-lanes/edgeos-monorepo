import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status
from sqlmodel import col, select

from app.api.shared.enums import UserRole
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.api.ticketing_step import crud
from app.api.ticketing_step.ordering import place_new_step, validate_flow_with_changes
from app.api.ticketing_step.schemas import (
    CopyStepsToFlowRequest,
    CopyStepsToFlowResponse,
    ResponseEditingSettings,
    TicketingStepCreate,
    TicketingStepPublic,
    TicketingStepReorderRequest,
    TicketingStepUpdate,
    validate_template_config,
)
from app.api.translation.service import (
    apply_ticketing_step_overlay,
    delete_translations_for_entity,
    get_translations_bulk,
    parse_accept_language,
)
from app.core.concurrency import run_async
from app.core.dependencies.users import (
    AdminOrApiKey_TicketingStepsRead,
    AdminOrApiKey_TicketingStepsWrite,
    AdminOrApiKeySession_TicketingStepsRead,
    AdminOrApiKeySession_TicketingStepsWrite,
    CurrentHuman,
    HumanTenantSession,
)
from app.services.image_ingestion import ImageIngestionService

router = APIRouter(prefix="/ticketing-steps", tags=["ticketing-steps"])


@router.get("/portal", response_model=ListModel[TicketingStepPublic])
def list_portal_ticketing_steps(
    db: HumanTenantSession,
    _: CurrentHuman,
    popup_id: uuid.UUID,
    accept_language: Annotated[str | None, Header(alias="Accept-Language")] = None,
    sales_flow_id: uuid.UUID | None = None,
) -> ListModel[TicketingStepPublic]:
    """List the enabled ticketing steps of one sales flow (portal-facing).

    Resolves the flow named by `sales_flow_id` (sdd/sales-flows D6 URL
    scheme — must belong to this popup, mirrors `_get_flow_or_404`), or the
    popup's primary flow when omitted. The resolved flow's own steps are
    the answer: since slice 2 nothing is inherited, so an empty list means
    this flow has no steps.
    """
    flow = _resolve_flow_or_404(db, popup_id, sales_flow_id)
    steps = crud.ticketing_steps_crud.find_portal_by_flow(db, flow.id)
    lang = parse_accept_language(accept_language)
    translations_map = (
        get_translations_bulk(db, "ticketing_step", [s.id for s in steps], lang)
        if lang
        else {}
    )
    results = []
    for s in steps:
        data = TicketingStepPublic.model_validate(s).model_dump()
        data = apply_ticketing_step_overlay(data, translations_map.get(s.id))
        results.append(TicketingStepPublic.model_validate(data))
    return ListModel[TicketingStepPublic](
        results=results,
        paging=Paging(offset=0, limit=len(steps), total=len(steps)),
    )


@router.get("", response_model=ListModel[TicketingStepPublic])
def list_ticketing_steps(
    db: AdminOrApiKeySession_TicketingStepsRead,
    _: AdminOrApiKey_TicketingStepsRead,
    popup_id: uuid.UUID | None = None,
    sales_flow_id: uuid.UUID | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[TicketingStepPublic]:
    """List ticketing steps.

    With `popup_id`, returns the step list of one flow: the one named by
    `sales_flow_id`, or the popup's primary flow when omitted. That list is
    exactly what the flow owns — since slice 2 there is no shared tier to
    fall back to.
    """
    if popup_id:
        flow = _resolve_flow_or_404(db, popup_id, sales_flow_id)
        steps, total = crud.ticketing_steps_crud.find_by_flow(
            db, flow.id, skip=skip, limit=limit
        )
    else:
        steps, total = crud.ticketing_steps_crud.find(db, skip=skip, limit=limit)

    return ListModel[TicketingStepPublic](
        results=[TicketingStepPublic.model_validate(s) for s in steps],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.post("/reorder", response_model=ListModel[TicketingStepPublic])
def reorder_ticketing_steps(
    body: TicketingStepReorderRequest,
    db: AdminOrApiKeySession_TicketingStepsWrite,
    _current_user: AdminOrApiKey_TicketingStepsWrite,
) -> ListModel[TicketingStepPublic]:
    """Reorder every step of one sales flow atomically.

    `step_ids` lists each of the flow's steps exactly once, in the new
    order; step `step_ids[i]` gets `order = i`. Only the final order is
    validated, so a drag that passes through an invalid intermediate state
    (which one-step-at-a-time PATCHes would) is accepted when it lands on a
    valid one.
    """
    flow = _get_flow_or_404(db, body.popup_id, body.sales_flow_id)
    steps = crud.ticketing_steps_crud.reorder_flow(db, flow.id, body.step_ids)
    return ListModel[TicketingStepPublic](
        results=[TicketingStepPublic.model_validate(s) for s in steps],
        paging=Paging(offset=0, limit=len(steps), total=len(steps)),
    )


@router.get("/{step_id}", response_model=TicketingStepPublic)
def get_ticketing_step(
    step_id: uuid.UUID,
    db: AdminOrApiKeySession_TicketingStepsRead,
    _: AdminOrApiKey_TicketingStepsRead,
) -> TicketingStepPublic:
    step = crud.ticketing_steps_crud.get(db, step_id)

    if not step:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticketing step not found",
        )

    return TicketingStepPublic.model_validate(step)


def _get_flow_or_404(db, popup_id: uuid.UUID, flow_id: uuid.UUID):
    """Verify a sales flow exists and belongs to this popup.

    Mirrors app.api.popup_reviewer.router._get_flow_or_404 (sdd/sales-flows
    D4) — prevents cross-popup flow injection via a client-supplied
    sales_flow_id.
    """
    from app.api.sales_flow.crud import sales_flows_crud

    flow = sales_flows_crud.get(db, flow_id)
    if not flow or flow.popup_id != popup_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found for this popup",
        )
    return flow


def _resolve_flow_or_404(db, popup_id: uuid.UUID, flow_id: uuid.UUID | None):
    """The flow a step read is scoped to: the requested one, or the popup's
    default flow when none was named.

    A missing compatibility default makes the legacy, unscoped step list
    unavailable rather than silently empty.
    """
    if flow_id is not None:
        return _get_flow_or_404(db, popup_id, flow_id)

    from app.api.sales_flow.crud import sales_flows_crud

    default_flow = sales_flows_crud.get_default_flow(db, popup_id)
    if default_flow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )
    return default_flow


def _validate_accommodation_properties_fk(
    template_config: dict | None,
    popup_id: uuid.UUID,
    db,
) -> None:
    """Every property offered by the step must belong to this popup.

    Same split as ticket-select: Pydantic checks the shape, the router checks
    existence. A stale id here would silently narrow the checkout to nothing,
    so it is rejected rather than ignored.
    """
    raw_ids = (template_config or {}).get("property_ids") or []
    if not raw_ids:
        return

    from app.api.accommodation.models import AccommodationProperties

    wanted: set[uuid.UUID] = set()
    for value in raw_ids:
        try:
            wanted.add(value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)))
        except (ValueError, AttributeError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid UUID in property_ids: {value}",
            ) from None

    found = {
        row.id
        for row in db.exec(
            select(AccommodationProperties).where(
                col(AccommodationProperties.id).in_(wanted),
                AccommodationProperties.popup_id == popup_id,
            )
        ).all()
    }
    missing = wanted - found
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "code": "invalid_accommodation_property",
                    "message": (
                        "One or more property_ids do not belong to this gathering"
                    ),
                }
            ],
        )


def _validate_template_config_fk(
    template: str | None,
    template_config: dict | None,
    popup_id: uuid.UUID,
    sales_flow_id: uuid.UUID,
    db,
) -> None:
    """Validate attendee category UUIDs against the step's sales flow.

    Pattern B (locked decision #1268): Pydantic validates UUID structure,
    router validates FK existence. This keeps schemas pure.
    """
    if template == "accommodation-booking":
        _validate_accommodation_properties_fk(template_config, popup_id, db)
        return
    if template != "ticket-select" or not template_config:
        return
    sections = template_config.get("sections") or []
    from app.api.attendee_category.crud import attendee_categories_crud

    all_uuids: list[uuid.UUID] = []
    for section in sections:
        cats = section.get("attendee_categories")
        if cats:
            for cat in cats:
                if isinstance(cat, str):
                    try:
                        all_uuids.append(uuid.UUID(cat))
                    except ValueError:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Invalid UUID in attendee_categories: {cat}",
                        )
                elif isinstance(cat, uuid.UUID):
                    all_uuids.append(cat)

    if all_uuids and set(all_uuids) - attendee_categories_crud.allowed_ids_for_flow(
        db, sales_flow_id
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "code": "invalid_attendee_category",
                    "message": "One or more attendee_categories UUIDs do not belong to this sales flow",
                }
            ],
        )


def _validate_meal_product_references(
    template: str | None,
    template_config: dict | None,
    popup_id: uuid.UUID,
    db,
) -> None:
    if template != "meal-plan-select" or not template_config:
        return

    product_ids = {
        uuid.UUID(str(product["product_id"]))
        for section in template_config.get("sections") or []
        for product in section.get("products") or []
    }
    if not product_ids:
        return

    from app.api.product.crud import products_crud

    products = products_crud.get_by_ids(db, list(product_ids))
    if len(products) != len(product_ids) or any(
        product.popup_id != popup_id or (product.category or "").lower() != "meal_plan"
        for product in products.values()
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="One or more meal plan products are invalid",
        )


@router.post(
    "", response_model=TicketingStepPublic, status_code=status.HTTP_201_CREATED
)
def create_ticketing_step(
    step_in: TicketingStepCreate,
    db: AdminOrApiKeySession_TicketingStepsWrite,
    current_user: AdminOrApiKey_TicketingStepsWrite,
) -> TicketingStepPublic:
    if current_user.role == UserRole.SUPERADMIN:
        from app.api.popup.crud import popups_crud

        popup = popups_crud.get(db, step_in.popup_id)
        if not popup:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Popup not found",
            )
        tenant_id = popup.tenant_id
    else:
        tenant_id = current_user.tenant_id

    _get_flow_or_404(db, step_in.popup_id, step_in.sales_flow_id)

    # Singleton guard: one enabled patron-preset step per flow
    # (sdd/sales-flows-rediseno slice 2).
    if step_in.template == "patron-preset" and step_in.is_enabled:
        crud.ticketing_steps_crud._assert_no_active_patron_preset(
            db, step_in.sales_flow_id
        )

    if step_in.allow_response_editing and step_in.step_type != "buyer":
        raise HTTPException(
            status_code=422,
            detail="Response editing is only supported for buyer form steps",
        )

    # FK existence check for attendee_categories in template_config (Pattern B, ADR-5)
    _validate_template_config_fk(
        step_in.template,
        step_in.template_config,
        step_in.popup_id,
        step_in.sales_flow_id,
        db,
    )
    _validate_meal_product_references(
        step_in.template, step_in.template_config, step_in.popup_id, db
    )

    step_data = step_in.model_dump()
    step_data["tenant_id"] = tenant_id

    # CDN image ingestion: rewrite external image URLs to CDN before commit.
    # Pattern B (async hook, mirrors _validate_template_config_fk precedent).
    # Fail-open: any per-URL failure keeps the original URL; the save still succeeds.
    _svc = ImageIngestionService()
    if step_data.get("template_config") is not None:
        step_data["template_config"] = run_async(
            _svc.ingest_template_config,
            step_data.get("template"),
            step_data["template_config"],
            tenant_id,
        )
    if step_data.get("watermark") is not None:
        step_data["watermark"] = run_async(
            _svc.ingest_url, step_data["watermark"], tenant_id
        )

    from app.api.ticketing_step.models import TicketingSteps

    step = TicketingSteps(**step_data)
    # Review & Confirm stays last: a step that would land after it (an append
    # with max+1) is placed right before it, renumbering the flow.
    place_new_step(db, step)

    db.add(step)
    db.commit()
    db.refresh(step)

    return TicketingStepPublic.model_validate(step)


@router.patch("/{step_id}", response_model=TicketingStepPublic)
def update_ticketing_step(
    step_id: uuid.UUID,
    step_in: TicketingStepUpdate,
    db: AdminOrApiKeySession_TicketingStepsWrite,
    _current_user: AdminOrApiKey_TicketingStepsWrite,
) -> TicketingStepPublic:
    step = crud.ticketing_steps_crud.get(db, step_id)

    if not step:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticketing step not found",
        )

    # Validate the effective state: a partial PATCH cannot bypass the deadline.
    editing_keys = {
        "allow_response_editing",
        "response_edit_deadline",
    }
    if editing_keys & step_in.model_fields_set:
        from pydantic import ValidationError

        try:
            settings = ResponseEditingSettings.model_validate(
                {
                    key: getattr(step_in, key)
                    if key in step_in.model_fields_set
                    else getattr(step, key)
                    for key in editing_keys
                }
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid response editing settings: a deadline and valid time zone are required",
            ) from exc
        if settings.allow_response_editing and step.step_type != "buyer":
            raise HTTPException(
                status_code=422,
                detail="Response editing is only supported for buyer form steps",
            )

    # Cannot disable a protected step
    if step.protected and step_in.is_enabled is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot disable a protected step",
        )

    # FK existence check for attendee_categories in template_config (Pattern B, ADR-5)
    effective_template = (
        step_in.template if "template" in step_in.model_fields_set else step.template
    )
    effective_config = (
        step_in.template_config
        if "template_config" in step_in.model_fields_set
        else step.template_config
    )
    if {"template", "template_config"} & step_in.model_fields_set:
        try:
            effective_config = validate_template_config(
                effective_template, effective_config
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        if "template_config" in step_in.model_fields_set:
            step_in.template_config = effective_config
    if effective_config is not None:
        _validate_template_config_fk(
            effective_template,
            effective_config,
            step.popup_id,
            step.sales_flow_id,
            db,
        )
        _validate_meal_product_references(
            effective_template, effective_config, step.popup_id, db
        )

    # CDN image ingestion: rewrite external image URLs to CDN before commit.
    # Pattern B (async hook). Fail-open: failures keep original URL; save succeeds.
    _svc = ImageIngestionService()
    if step_in.template_config is not None:
        step_in.template_config = run_async(
            _svc.ingest_template_config,
            effective_template,
            step_in.template_config,
            step.tenant_id,
        )
    if step_in.watermark is not None:
        step_in.watermark = run_async(
            _svc.ingest_url, step_in.watermark, step.tenant_id
        )

    # Review & Confirm must stay the last step. Validated on the flow as it
    # would be after this PATCH, with the flow's rows locked (after image
    # ingestion, so no lock is held across network calls). Only `order`
    # changes where a step sits.
    if "order" in step_in.model_fields_set and step_in.order is not None:
        validate_flow_with_changes(
            db, step.sales_flow_id, changes={step.id: {"order": step_in.order}}
        )

    updated = crud.ticketing_steps_crud.update(db, step, step_in)
    return TicketingStepPublic.model_validate(updated)


@router.delete("/{step_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ticketing_step(
    step_id: uuid.UUID,
    db: AdminOrApiKeySession_TicketingStepsWrite,
    _current_user: AdminOrApiKey_TicketingStepsWrite,
) -> None:
    step = crud.ticketing_steps_crud.get(db, step_id)

    if not step:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticketing step not found",
        )

    if step.protected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete a protected step",
        )

    delete_translations_for_entity(db, "ticketing_step", step.id)
    crud.ticketing_steps_crud.delete(db, step)


@router.post("/copy-to-flow/{target_flow_id}", response_model=CopyStepsToFlowResponse)
def copy_steps_to_flow(
    target_flow_id: uuid.UUID,
    body: CopyStepsToFlowRequest,
    db: AdminOrApiKeySession_TicketingStepsWrite,
    _current_user: AdminOrApiKey_TicketingStepsWrite,
) -> CopyStepsToFlowResponse:
    """Copy another flow's checkout steps into `target_flow_id`.

    How a new flow gets a checkout without inheriting one
    (sdd/sales-flows-rediseno R3). The target's own steps are replaced, so
    calling twice does not append. `source_flow_id` must belong to the same
    popup and have the same type as the target — an incompatible flow is
    rejected rather than silently ignored.
    """
    from app.api.sales_flow.crud import sales_flows_crud

    target_flow = sales_flows_crud.get(db, target_flow_id)
    if not target_flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )

    source_flow = sales_flows_crud.get(db, body.source_flow_id)
    if not source_flow or source_flow.popup_id != target_flow.popup_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found for this popup",
        )
    if source_flow.type != target_flow.type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Source sales flow must have the same type as the target flow",
        )

    copied = crud.ticketing_steps_crud.copy_steps_to_flow(
        db,
        tenant_id=target_flow.tenant_id,
        popup_id=target_flow.popup_id,
        target_flow_id=target_flow.id,
        source_flow_id=source_flow.id,
    )
    return CopyStepsToFlowResponse(steps=copied)
