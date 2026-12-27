import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.api.popup.models import Popups
from app.api.popup_reviewer.crud import popup_reviewers_crud
from app.api.sales_flow import crud
from app.api.sales_flow.application_defaults import seed_application_defaults
from app.api.sales_flow.crud import START_FRESH
from app.api.sales_flow.models import SalesFlows
from app.api.sales_flow.readiness import flows_readiness
from app.api.sales_flow.resolver import build_checkout_config, resolve_flow
from app.api.sales_flow.schemas import (
    EFFECTIVE_CONFIG_FIELDS,
    FlowSettingsByType,
    FlowStartPreview,
    SalesFlowApplicationEntryPublic,
    SalesFlowCheckoutConfig,
    SalesFlowCreate,
    SalesFlowPortalPublic,
    SalesFlowPriceSummary,
    SalesFlowPublic,
    SalesFlowReadiness,
    SalesFlowReviewersMode,
    SalesFlowType,
    SalesFlowUpdate,
    fields_for,
    parse_portal_theme_config,
)
from app.api.shared.enums import ApplicationLayout
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.api.shared.theme import ThemeEditor, published_tenant_theme
from app.api.shared.theme_schemas import ThemeDraftUpdate, ThemeStateResponse
from app.api.ticketing_step.constants import seed_confirm_step_for_flow
from app.core.concurrency import run_async
from app.core.dependencies.users import (
    CurrentAdmin,
    CurrentHuman,
    CurrentOperator,
    CurrentWriter,
    HumanTenantSession,
    OperatorOrApiKey_ProductsRead,
    OperatorOrApiKeySession_ProductsRead,
    SessionDep,
    TenantSession,
)
from app.services.restrictions.schemas import assert_restriction_rule_allowed_for_type
from app.services.simplefi.account import (
    SimpleFIAccountError,
    apply_simplefi_account,
    resolve_saved_simplefi_account,
    simplefi_account_http_error,
)

router = APIRouter(prefix="/sales-flows", tags=["sales-flows"])


def _portal_flow_public(
    flow: SalesFlows, price_summary: SalesFlowPriceSummary | None
) -> SalesFlowPortalPublic:
    """Build the Portal allowlist without exposing sales-flow configuration."""
    return SalesFlowPortalPublic(
        id=flow.id,
        slug=flow.slug,
        name=flow.name,
        order=flow.order,
        type=flow.type,
        price_summary=price_summary,
        theme_config=parse_portal_theme_config(flow.theme_config),
        ticket_sales_status=flow.ticket_sales_status,
        coming_soon_title=flow.coming_soon_title,
        coming_soon_message=flow.coming_soon_message,
    )


def _portal_flows_listing(
    db: Session, flows: list[SalesFlows]
) -> ListModel[SalesFlowPortalPublic]:
    """A portal listing of ``flows``, their prices read in one batch."""
    summaries = crud.sales_flows_crud.resolve_portal_price_summaries(db, flows)
    return ListModel[SalesFlowPortalPublic](
        results=[_portal_flow_public(flow, summaries[flow.id]) for flow in flows],
        paging=Paging(offset=0, limit=len(flows), total=len(flows)),
    )


@router.get("/portal", response_model=ListModel[SalesFlowPortalPublic])
def list_portal_sales_flows(
    db: HumanTenantSession,
    _: CurrentHuman,
    popup_id: uuid.UUID,
) -> ListModel[SalesFlowPortalPublic]:
    """List a popup's portal-listed application flows (Portal).

    Backs the FlowPicker (sdd/sales-flows G0, task 9.4) — shown only when
    more than one flow is returned here. `direct_url_only` flows and
    non-application flows never appear, but remain reachable by direct URL
    (see the checkout runtime and `resolve_flow`).
    """
    flows = crud.sales_flows_crud.find_portal_listed(db, popup_id)
    return _portal_flows_listing(db, flows)


@router.get("/portal/application", response_model=SalesFlowApplicationEntryPublic)
def resolve_portal_application_flow(
    db: HumanTenantSession,
    _: CurrentHuman,
    popup_id: uuid.UUID,
    identifier: str,
) -> SalesFlowApplicationEntryPublic:
    """Resolve an application entry link by slug or ID, including unlisted flows.

    Visibility controls discovery only. The popup, flow status and flow type
    still gate entry, using the same rules as the checkout resolver.
    """
    flow = crud.sales_flows_crud.get_by_slug(db, popup_id, identifier)
    if flow is None:
        try:
            flow_id = uuid.UUID(identifier)
        except ValueError:
            flow_id = None
        if flow_id is not None:
            flow = crud.sales_flows_crud.get(db, flow_id)
    if flow is None or flow.popup_id != popup_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found for this popup",
        )
    resolved = resolve_flow(
        db,
        db.get(Popups, popup_id),
        flow.slug,
        require_types={SalesFlowType.application},
    )
    return SalesFlowApplicationEntryPublic(
        **_portal_flow_public(
            resolved,
            crud.sales_flows_crud.resolve_portal_price_summary(db, resolved),
        ).model_dump(),
        requires_application_fee=bool(resolved.requires_application_fee),
        application_fee_amount=resolved.application_fee_amount,
        application_layout=resolved.application_layout or ApplicationLayout.single_page,
    )


@router.get("/portal/upsale", response_model=ListModel[SalesFlowPortalPublic])
def list_portal_upsale_flows(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    popup_id: uuid.UUID,
) -> ListModel[SalesFlowPortalPublic]:
    """List a popup's portal-listed upsale flows the current human is
    eligible for (Portal, sdd/sales-flows G0 #2/#3, D8, task 13.3).

    Deliberately a separate endpoint from `/portal` (which backs the
    application FlowPicker and assumes application-type flows only — mixing
    upsale flows into that response would break its single-flow
    auto-select semantics). Eligibility is "any APPROVED payment anywhere
    in the popup", evaluated live; an ineligible human sees an empty
    catalog here rather than an error, matching every other portal listing.
    """
    from app.api.application.crud import applications_crud  # noqa: PLC0415

    flows = applications_crud.resolve_upsale_catalog(db, current_human.id, popup_id)
    return _portal_flows_listing(db, flows)


@router.get("/portal/direct", response_model=ListModel[SalesFlowPortalPublic])
def list_portal_direct_sales_flows(
    db: HumanTenantSession,
    _: CurrentHuman,
    popup_id: uuid.UUID,
) -> ListModel[SalesFlowPortalPublic]:
    """List a popup's open, portal-listed direct sales options (Portal)."""
    flows = crud.sales_flows_crud.find_portal_listed(
        db, popup_id, type=SalesFlowType.direct
    )
    return _portal_flows_listing(db, flows)


@router.get("/portal/checkout-config", response_model=SalesFlowCheckoutConfig)
def get_portal_checkout_config(
    db: HumanTenantSession,
    _: CurrentHuman,
    popup_id: uuid.UUID,
    sales_flow_id: uuid.UUID | None = None,
) -> SalesFlowCheckoutConfig:
    """The settings a door's checkout screen renders from (Portal).

    Names the flow the same way the portal ticketing steps do: the requested
    one, which must belong to this popup, or the popup's default flow when
    omitted. The anonymous checkout gets the same object inside its runtime.
    """
    if sales_flow_id is None:
        flow = crud.sales_flows_crud.get_default_flow(db, popup_id)
    else:
        flow = crud.sales_flows_crud.get(db, sales_flow_id)
        if flow is not None and flow.popup_id != popup_id:
            flow = None
    if flow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found for this popup",
        )
    return build_checkout_config(flow)


def _raise_on_default_conflict(exc: IntegrityError) -> NoReturn:
    if "uq_sales_flows_default_per_popup" in str(getattr(exc, "orig", exc)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This popup already has a primary sales flow",
        ) from exc
    raise exc


@router.get("", response_model=ListModel[SalesFlowPublic])
def list_sales_flows(
    db: OperatorOrApiKeySession_ProductsRead,
    _: OperatorOrApiKey_ProductsRead,
    popup_id: uuid.UUID,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[SalesFlowPublic]:
    """List sales flows for a popup (BO only)."""
    flows, total = crud.sales_flows_crud.find_by_popup(
        db, popup_id=popup_id, skip=skip, limit=limit
    )
    return ListModel[SalesFlowPublic](
        results=[SalesFlowPublic.model_validate(f) for f in flows],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/readiness", response_model=list[SalesFlowReadiness])
def list_sales_flow_readiness(
    db: TenantSession,
    _: CurrentOperator,
    popup_id: uuid.UUID,
) -> list[SalesFlowReadiness]:
    """What each flow of a popup is missing before it can sell (BO only).

    Declared before `/{flow_id}`: FastAPI matches routes in declaration
    order, so a literal path that a UUID converter would also accept has to
    come first.
    """
    flows, _total = crud.sales_flows_crud.find_by_popup(
        db, popup_id=popup_id, limit=100
    )
    return flows_readiness(db, popup_id, flows)


@router.get("/settings-by-type", response_model=FlowSettingsByType)
def list_settings_by_type(
    _db: TenantSession,
    _: CurrentOperator,
) -> FlowSettingsByType:
    """Which settings each kind of flow can use (BO only).

    Static, and deliberately not a constant in the backoffice: the same
    knowledge decides what a new flow is seeded with and what a copy carries
    across, so the screen that renders the fields reads it from the one place
    that already owns it.

    Declared before `/{flow_id}`, like every other literal path here.
    """
    return FlowSettingsByType(
        settings={
            flow_type.value: [
                *fields_for(flow_type.value),
                "simplefi_api_key",
            ]
            for flow_type in SalesFlowType
        }
    )


@router.get("/preview", response_model=FlowStartPreview)
def preview_sales_flow_start(
    db: TenantSession,
    _: CurrentOperator,
    popup_id: uuid.UUID,
    type: SalesFlowType = SalesFlowType.application,  # noqa: A002
    start_from: str | None = None,
) -> FlowStartPreview:
    """What a way in would begin with, before anyone opens it (BO only).

    The creation screen asks somebody to choose a starting point, and the only
    way to choose well is to see what each one brings. This answers that with
    the same code that will do the seeding, so the screen cannot promise
    something creation will not deliver.

    Declared before `/{flow_id}`: FastAPI matches in declaration order, so a
    literal path a UUID converter would also accept has to come first.
    """
    from app.api.popup.crud import popups_crud  # noqa: PLC0415

    if popups_crud.get(db, popup_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    try:
        start = crud.sales_flows_crud.resolve_start(
            db, popup_id, type.value, start_from
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    usable = fields_for(type.value)
    starts_with = {
        name: start.values.get(name)
        for name in usable
        if start.values.get(name) is not None
    }
    left_empty = [name for name in usable if name not in starts_with]

    # Only what the source actually holds, so the screen says "the signing
    # secret will not come across" rather than listing settings the source
    # never had either.
    not_carried_over = [
        name
        for name in EFFECTIVE_CONFIG_FIELDS
        if name not in usable and start.values.get(name) is not None
    ]

    return FlowStartPreview(
        flow_type=type,
        source_kind=start.kind,
        source_name=start.name,
        starts_with=starts_with,
        left_empty=left_empty,
        not_carried_over=not_carried_over,
    )


@router.get("/{flow_id}", response_model=SalesFlowPublic)
def get_sales_flow(
    flow_id: uuid.UUID,
    db: OperatorOrApiKeySession_ProductsRead,
    _: OperatorOrApiKey_ProductsRead,
) -> SalesFlowPublic:
    """Get a single sales flow (BO only)."""
    flow = crud.sales_flows_crud.get(db, flow_id)
    if not flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )
    return SalesFlowPublic.model_validate(flow)


@router.post("", response_model=SalesFlowPublic, status_code=status.HTTP_201_CREATED)
def create_sales_flow(
    flow_in: SalesFlowCreate,
    db: TenantSession,
    _current_user: CurrentWriter,
) -> SalesFlowPublic:
    """Create a sales flow (BO only). tenant_id is derived from the popup."""
    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db, flow_in.popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    existing = crud.sales_flows_crud.get_by_slug(db, flow_in.popup_id, flow_in.slug)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sales flow with this slug already exists for this popup",
        )

    # A key SimpleFI rejects fails here, not at the first buyer's checkout.
    try:
        _, simplefi_account = run_async(
            resolve_saved_simplefi_account,
            stored_key=None,
            new_key=flow_in.simplefi_api_key,
            key_in_request=True,
            has_account=False,
        )
    except SimpleFIAccountError as exc:
        raise simplefi_account_http_error(exc) from None

    try:
        flow = crud.sales_flows_crud.create(
            db,
            flow_in,
            tenant_id=popup.tenant_id,
            commit=False,
        )
        if simplefi_account is not None:
            apply_simplefi_account(flow, simplefi_account)

        # Application flows still need their system form defaults when they
        # start from scratch. An explicit source is copied separately.
        if flow_in.start_from is None or flow_in.start_from == START_FRESH:
            seed_application_defaults(db, popup=popup, flow=flow)

        # Omitted start_from and explicit "fresh" both start from scratch.
        if flow_in.start_from is None or flow_in.start_from == START_FRESH:
            seed_confirm_step_for_flow(
                db,
                popup_id=flow.popup_id,
                tenant_id=flow.tenant_id,
                sales_flow_id=flow.id,
                commit=False,
            )

        db.commit()
        db.refresh(flow)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        _raise_on_default_conflict(exc)
    except Exception:
        db.rollback()
        raise

    return SalesFlowPublic.model_validate(flow)


@router.patch("/{flow_id}", response_model=SalesFlowPublic)
def update_sales_flow(
    flow_id: uuid.UUID,
    flow_in: SalesFlowUpdate,
    db: TenantSession,
    _current_user: CurrentWriter,
) -> SalesFlowPublic:
    """Update a sales flow (BO only)."""
    flow = crud.sales_flows_crud.get(db, flow_id)
    if not flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )

    if flow_in.slug and flow_in.slug != flow.slug:
        existing = crud.sales_flows_crud.get_by_slug(db, flow.popup_id, flow_in.slug)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A sales flow with this slug already exists for this popup",
            )

    # sdd/sales-flows G3 checkpoint 12.8 (CONFIRMED 2026-08-04): a
    # type=direct flow can never resolve human_profile_field (no Humans row
    # for an anonymous buyer), so re-validate whenever EITHER the type or
    # the rule itself changes — a type flip alone can invalidate a
    # previously-valid rule left untouched by this request.
    if flow_in.type is not None or "restriction_rule" in flow_in.model_fields_set:
        effective_type = flow_in.type.value if flow_in.type is not None else flow.type
        effective_rule = (
            flow_in.restriction_rule
            if "restriction_rule" in flow_in.model_fields_set
            else flow.restriction_rule
        )
        try:
            assert_restriction_rule_allowed_for_type(
                effective_rule, flow_type=effective_type
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    if flow_in.reviewers_mode is not None:
        has_flow_reviewers = popup_reviewers_crud.has_flow_reviewers(db, flow_id)
        if (
            flow_in.reviewers_mode == SalesFlowReviewersMode.override
            and not has_flow_reviewers
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "This sales flow has no reviewers of its own. "
                    "Add a reviewer for this flow before enabling override mode."
                ),
            )
        if (
            flow_in.reviewers_mode == SalesFlowReviewersMode.inherit
            and has_flow_reviewers
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "This sales flow still has reviewers of its own. "
                    "Remove them before switching back to the popup's shared reviewers."
                ),
            )

    # Installment terms are validated on the RESULT of the patch, not on the
    # payload: a request that only flips `installments_enabled` would otherwise
    # look valid on its own while leaving the flow promising a plan it has no
    # ceiling or deadline for — which SimpleFi rejects at the checkout, in
    # front of the buyer.
    _assert_installments_valid(flow, flow_in)

    # A new API key is checked against SimpleFI before anything is written.
    try:
        (
            simplefi_account_changed,
            simplefi_account,
        ) = run_async(
            resolve_saved_simplefi_account,
            stored_key=flow.simplefi_api_key,
            new_key=flow_in.simplefi_api_key,
            key_in_request="simplefi_api_key" in flow_in.model_fields_set,
            has_account=flow.simplefi_merchant_id is not None,
        )
    except SimpleFIAccountError as exc:
        raise simplefi_account_http_error(exc) from None

    try:
        for field, value in flow_in.model_dump(exclude_unset=True).items():
            setattr(flow, field, value)
        if simplefi_account_changed:
            apply_simplefi_account(flow, simplefi_account)
        db.add(flow)

        # Keep the flag and its form section in the same transaction. Also
        # repair flows whose flag was committed before a previous section
        # creation failed, even when this PATCH only changes another field.
        if flow.allows_scholarship:
            _ensure_scholarship_section(db, flow)

        db.commit()
        db.refresh(flow)
    except IntegrityError as exc:
        db.rollback()
        _raise_on_default_conflict(exc)
    except Exception:
        db.rollback()
        raise

    return SalesFlowPublic.model_validate(flow)


def _assert_installments_valid(flow: SalesFlows, flow_in: SalesFlowUpdate) -> None:
    """Validate the installment terms a flow will hold once this patch lands."""
    from app.api.popup.schemas import validate_popup_installments_config

    def merged(name: str):
        return (
            getattr(flow_in, name)
            if name in flow_in.model_fields_set
            else getattr(flow, name)
        )

    if not merged("installments_enabled"):
        return
    try:
        validate_popup_installments_config(
            enabled=True,
            max_installments=merged("installments_max"),
            deadline=merged("installments_deadline"),
            interval_count=merged("installments_interval_count") or 1,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


def _ensure_scholarship_section(db: Session, flow: SalesFlows) -> None:
    """Give a flow the scholarship section its form needs, once."""
    from app.api.base_field_config.constants import DEFAULT_SECTIONS
    from app.api.form_section.models import FormSections

    section_def = DEFAULT_SECTIONS["scholarship"]
    existing = db.exec(
        select(FormSections).where(
            FormSections.sales_flow_id == flow.id,
            FormSections.kind == section_def["kind"],
        )
    ).first()
    if existing is not None:
        return
    db.add(
        FormSections(
            tenant_id=flow.tenant_id,
            popup_id=flow.popup_id,
            sales_flow_id=flow.id,
            label=section_def["label"],
            order=section_def["order"],
            protected=True,
            kind=section_def["kind"],
        )
    )


@router.delete("/{flow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sales_flow(
    flow_id: uuid.UUID,
    db: TenantSession,
    current_user: CurrentWriter,
) -> None:
    """Delete an unused sales flow and its owned configuration (BO only)."""
    flow = crud.sales_flows_crud.get(db, flow_id)
    if not flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )
    # Deleting used to fail on anything at all that pointed at the flow, which
    # in practice meant the checkout steps the product had seeded into it
    # seconds earlier — so a flow nobody had ever sold through could not be
    # removed, and the reason given was "configuration attached", which named
    # our own doing as the obstacle.
    #
    # What must stop a delete is a record of something somebody did. Those are
    # counted and named, because "cannot be deleted" tells an operator nothing
    # about what to do next.
    blocking = crud.history_blocking_delete(db, flow.id)
    if blocking:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This sales flow cannot be deleted because people have used it: "
                + ", ".join(
                    f"{count} {noun}{'' if count == 1 else 's'}"
                    for noun, count in blocking
                )
                + "."
            ),
        )

    from app.api.audit_log.actor import actor_from_user
    from app.api.audit_log.constants import AuditAction, AuditEntityType
    from app.api.audit_log.crud import audit_logs_crud
    from app.api.base_field_config.crud import base_field_configs_crud
    from app.api.form_field.crud import form_fields_crud
    from app.api.form_section.crud import form_sections_crud

    sections, _ = form_sections_crud.find_by_flow(db, flow.id, limit=None)
    fields, _ = form_fields_crud.find_by_flow(db, flow.id, limit=1000)
    base_fields = base_field_configs_crud.find_by_flow(db, flow.id)
    audit_logs_crud.record(
        db,
        tenant_id=flow.tenant_id,
        actor=actor_from_user(current_user),
        action=AuditAction.SALES_FLOW_DELETED,
        entity_type=AuditEntityType.SALES_FLOW,
        entity_id=flow.id,
        entity_label=flow.name,
        popup_id=flow.popup_id,
        details={
            "slug": flow.slug,
            "type": flow.type,
            "deleted_configuration": {
                "sections": len(sections),
                "custom_fields": len(fields),
                "base_fields": len(base_fields),
            },
        },
    )

    try:
        crud.delete_flow_and_its_configuration(db, flow)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This sales flow is still in use and cannot be deleted",
        ) from exc


def _sales_flow_theme(
    flow_id: uuid.UUID,
    request: Request,
    _: CurrentAdmin,
    db: TenantSession,
    main_db: SessionDep,
) -> ThemeEditor:
    flow = db.get(SalesFlows, flow_id, with_for_update=request.method != "GET")
    if flow is None:
        raise HTTPException(status_code=404, detail="Sales flow not found")
    popup = db.get(Popups, flow.popup_id)
    if popup is None or popup.tenant_id != flow.tenant_id:
        raise HTTPException(status_code=404, detail="Popup not found")
    return ThemeEditor(
        db, flow, (published_tenant_theme(main_db, flow.tenant_id), popup.theme_config)
    )


SalesFlowTheme = Annotated[ThemeEditor, Depends(_sales_flow_theme)]


@router.get("/{flow_id}/theme")
def get_sales_flow_theme(editor: SalesFlowTheme) -> ThemeStateResponse:
    return editor.state()


@router.put("/{flow_id}/theme/draft")
def save_sales_flow_theme_draft(
    body: ThemeDraftUpdate, editor: SalesFlowTheme
) -> ThemeStateResponse:
    return editor.save_draft(body.theme_config)


@router.post("/{flow_id}/theme/publish")
def publish_sales_flow_theme(editor: SalesFlowTheme) -> ThemeStateResponse:
    return editor.publish()


@router.delete("/{flow_id}/theme/draft")
def discard_sales_flow_theme_draft(editor: SalesFlowTheme) -> ThemeStateResponse:
    return editor.save_draft(None)
