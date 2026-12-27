import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.payment.crud import payments_crud
from app.api.payment.schemas import PaymentStatus
from app.api.popup import crud
from app.api.popup.guards import (
    CallerToken,
    ensure_api_key_popup,
    is_popup_scoped_api_key,
)
from app.api.popup.models import PopupHomePages, Popups
from app.api.popup.schemas import (
    CheckoutPreviewTokenPublic,
    PopupAdmin,
    PopupCheckInPublic,
    PopupCreate,
    PopupHomeAdmin,
    PopupHomePublic,
    PopupHomeUpdate,
    PopupPublic,
    PopupStatus,
    PopupUpdate,
    validate_popup_date_range,
)
from app.api.popup.status import is_popup_ended
from app.api.sales_flow.crud import default_flow_name
from app.api.shared.enums import LandingMode, UserRole
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.api.shared.theme import ThemeEditor, published_tenant_theme
from app.api.shared.theme_schemas import ThemeDraftUpdate, ThemeStateResponse
from app.api.ticketing_step.constants import seed_ticketing_steps_for_popup
from app.api.translation.service import (
    TRANSLATABLE_FIELDS,
    apply_translation_overlay,
    delete_translations_for_entity,
    get_translations_bulk,
    get_translations_for_entity,
    parse_accept_language,
)
from app.core.concurrency import run_async
from app.core.dependencies.users import (
    CurrentAdmin,
    CurrentCheckInOperatorJwtOnly,
    CurrentHuman,
    CurrentOperatorJwtOnly,
    HumanTenantSession,
    SessionDep,
    TenantSession,
)
from app.services.image_ingestion import ImageIngestionService
from app.services.simplefi.account import (
    SimpleFIAccountError,
    apply_simplefi_account,
    resolve_saved_simplefi_account,
    simplefi_account_http_error,
)
from app.utils.checkout_preview import mint_checkout_preview_token

router = APIRouter(prefix="/popups", tags=["popups"])


def _default_flow_or_404(db, popup_id: uuid.UUID):
    """The compatibility default targeted by legacy popup-level settings."""
    from app.api.sales_flow.crud import sales_flows_crud

    flow = sales_flows_crud.get_default_flow(db, popup_id)
    if flow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sales flow not found",
        )
    return flow


@router.get("/check-in/list", response_model=ListModel[PopupCheckInPublic])
def list_check_in_popups(
    db: TenantSession,
    _: CurrentCheckInOperatorJwtOnly,
    search: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[PopupCheckInPublic]:
    """Operational popup data only; never expose administrative configuration."""
    popups, total = crud.find(
        db, skip=skip, limit=limit, search=search, search_fields=["name"]
    )
    return ListModel[PopupCheckInPublic](
        results=[PopupCheckInPublic.model_validate(p) for p in popups],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/check-in/{popup_id}", response_model=PopupCheckInPublic)
def get_check_in_popup(
    popup_id: uuid.UUID,
    db: TenantSession,
    _: CurrentCheckInOperatorJwtOnly,
) -> PopupCheckInPublic:
    """Get the scanner's allowlisted projection within its tenant."""
    popup = crud.get(db, popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )
    return PopupCheckInPublic.model_validate(popup)


@router.get("", response_model=ListModel[PopupAdmin])
def list_popups(
    db: TenantSession,
    _: CurrentOperatorJwtOnly,
    search: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[PopupAdmin]:
    popups, total = crud.find(
        db, skip=skip, limit=limit, search=search, search_fields=["name"]
    )

    return ListModel[PopupAdmin](
        results=_with_flow_kinds(
            db, popups, [PopupAdmin.model_validate(p) for p in popups]
        ),
        paging=Paging(
            offset=skip,
            limit=limit,
            total=total,
        ),
    )


def _with_timezones(db, popups: list, models: list[PopupPublic]) -> list:
    """Stamp each portal popup with its timezone, in one query for the page."""
    from app.api.event_settings.crud import event_settings_crud

    timezones = event_settings_crud.get_popup_timezones(db, [p.id for p in popups])
    for popup, model in zip(popups, models, strict=True):
        model.timezone = timezones.get(popup.id, "UTC")
    return models


def _with_events_enabled(
    db, popups: list, models: list[PopupPublic], human_id: uuid.UUID | None
) -> list:
    """Stamp each popup with whether this caller has a calendar to open."""
    from app.services.calendar_access import (
        CalendarView,
        calendar_views,
        is_calendar_public,
    )

    if human_id is None:
        for popup, model in zip(popups, models, strict=True):
            model.events_enabled = is_calendar_public(popup)
        return models
    views = calendar_views(db, popups, human_id)
    for popup, model in zip(popups, models, strict=True):
        model.events_enabled = views[popup.id] != CalendarView.none
    return models


def _with_flow_kinds(db, popups: list, models: list) -> list:
    """Stamp each serialized popup with what its doors do.

    One grouped query for the page (`flow_kinds_for_popups`), because this is
    read on every portal list and a lazy lookup per row would be an N+1 nobody
    notices until it is slow.
    """
    from app.api.sales_flow.crud import flow_kinds_for_popups

    kinds = flow_kinds_for_popups(db, [p.id for p in popups])
    for popup, model in zip(popups, models, strict=True):
        takes, sells = kinds.get(popup.id, (True, False))
        model.takes_applications = takes
        model.sells_directly = sells
    return models


@router.get("/public/list", response_model=list[PopupPublic])
def list_public_popups(
    session: SessionDep,
    x_tenant_id: Annotated[uuid.UUID, Header(alias="X-Tenant-Id")],
) -> list[PopupPublic]:
    """List open popups for a tenant (public, no auth required). Used by checkout flow.

    Open means active and not past its last day (``is_popup_open``).
    """
    popups = crud.list_open_popups(session, tenant_id=x_tenant_id)
    models = [PopupPublic.model_validate(p) for p in popups]
    _with_events_enabled(session, popups, models, None)
    return _with_flow_kinds(session, popups, _with_timezones(session, popups, models))


@router.get("/{popup_id}", response_model=PopupAdmin)
def get_popup(
    popup_id: uuid.UUID,
    db: TenantSession,
    _: CurrentOperatorJwtOnly,
) -> PopupAdmin:
    popup = crud.get(db, popup_id)

    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    return _with_flow_kinds(db, [popup], [PopupAdmin.model_validate(popup)])[0]


@router.get("/{popup_id}/home", response_model=PopupHomeAdmin)
def get_popup_home(
    popup_id: uuid.UUID,
    db: TenantSession,
    _: CurrentOperatorJwtOnly,
) -> PopupHomeAdmin:
    popup = crud.get(db, popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    home = db.get(PopupHomePages, popup.id)
    if home is None:
        return PopupHomeAdmin(
            enabled=popup.custom_home_enabled,
            html=None,
            version=0,
            updated_at=None,
        )
    return PopupHomeAdmin(
        enabled=popup.custom_home_enabled,
        html=home.html,
        version=home.version,
        updated_at=home.updated_at,
    )


@router.patch("/{popup_id}/home", response_model=PopupHomeAdmin)
def update_popup_home(
    popup_id: uuid.UUID,
    popup_in: PopupHomeUpdate,
    db: TenantSession,
    _current_user: CurrentOperatorJwtOnly,
) -> PopupHomeAdmin:
    popup = crud.get(db, popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    # Serialize writers before comparing versions. Under PostgreSQL's default
    # READ COMMITTED isolation, a waiter sees the version committed by the
    # previous editor after acquiring this lock.
    home = db.exec(
        select(PopupHomePages)
        .where(PopupHomePages.popup_id == popup.id)
        .with_for_update()
    ).one_or_none()
    current_version = home.version if home is not None else 0
    if popup_in.version != current_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Home page was updated elsewhere. Reload before saving your changes."
            ),
        )

    if home is None:
        home = PopupHomePages(
            popup_id=popup.id,
            tenant_id=popup.tenant_id,
            html=popup_in.html,
            version=1,
        )
    else:
        home.html = popup_in.html
        home.version += 1

    popup.custom_home_enabled = popup_in.enabled
    db.add(home)
    db.add(popup)
    try:
        db.commit()
    except IntegrityError as exc:
        # Two first writes can both observe the absent row. The primary key
        # resolves the race; report the same optimistic-concurrency contract.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Home page was updated elsewhere. Reload before saving your changes."
            ),
        ) from exc
    db.refresh(home)

    return PopupHomeAdmin(
        enabled=popup.custom_home_enabled,
        html=home.html,
        version=home.version,
        updated_at=home.updated_at,
    )


@router.post(
    "/{popup_id}/checkout-preview-token",
    response_model=CheckoutPreviewTokenPublic,
)
def create_checkout_preview_token(
    popup_id: uuid.UUID,
    db: TenantSession,
    _: CurrentOperatorJwtOnly,
) -> CheckoutPreviewTokenPublic:
    """Mint a short-lived token that unlocks this popup's checkout runtime.

    The backoffice's ticketing-step live preview embeds the real portal
    checkout in an iframe; the portal calls the public runtime endpoint with
    this token so a popup that is still draft renders instead of 403-ing. The
    token is read-only, scoped to this popup, and expires in 15 minutes.
    """
    popup = crud.get(db, popup_id)

    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    token, expires_at = mint_checkout_preview_token(popup.id)
    return CheckoutPreviewTokenPublic(token=token, expires_at=expires_at)


@router.post("", response_model=PopupAdmin, status_code=status.HTTP_201_CREATED)
def create_popup(
    popup_in: PopupCreate,
    db: TenantSession,
    current_user: CurrentOperatorJwtOnly,
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
) -> PopupAdmin:
    if (
        popup_in.sidebar_config is not None or popup_in.theme_config is not None
    ) and current_user.role not in {
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can customize the portal sidebar or theme",
        )

    if current_user.role == UserRole.SUPERADMIN:
        if x_tenant_id:
            popup_in.tenant_id = uuid.UUID(x_tenant_id)
        elif popup_in.tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Superadmin must provide tenant_id",
            )
    else:
        popup_in.tenant_id = current_user.tenant_id

    existing = crud.get_by_slug(db, popup_in.slug)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A popup with this slug already exists in this tenant",
        )

    # A key SimpleFI rejects fails here, not at the first buyer's checkout.
    try:
        _, simplefi_account = run_async(
            resolve_saved_simplefi_account,
            stored_key=None,
            new_key=popup_in.simplefi_api_key,
            key_in_request=True,
            has_account=False,
        )
    except SimpleFIAccountError as exc:
        raise simplefi_account_http_error(exc) from None

    # CDN image ingestion: rewrite external image URLs to CDN before commit.
    # Pattern B (async hook). Fail-open: any per-URL failure keeps the original URL.
    _svc = ImageIngestionService()
    tenant_id = popup_in.tenant_id  # already resolved above
    if popup_in.image_url is not None:
        popup_in.image_url = run_async(_svc.ingest_url, popup_in.image_url, tenant_id)
    if popup_in.icon_url is not None:
        popup_in.icon_url = run_async(_svc.ingest_url, popup_in.icon_url, tenant_id)
    if popup_in.favicon_url is not None:
        popup_in.favicon_url = run_async(
            _svc.ingest_url, popup_in.favicon_url, tenant_id
        )
    if popup_in.express_checkout_background is not None:
        popup_in.express_checkout_background = run_async(
            _svc.ingest_url, popup_in.express_checkout_background, tenant_id
        )

    try:
        popup = crud.create(db, popup_in)
    except IntegrityError as exc:
        db.rollback()
        if "uq_popups_tenant_slug" in str(getattr(exc, "orig", exc)):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A popup with this slug already exists in this tenant",
            )
        raise

    if simplefi_account is not None:
        apply_simplefi_account(popup, simplefi_account)
        db.add(popup)
        db.commit()
        db.refresh(popup)

    # The default flow was provisioned in the same transaction as the popup
    # (task 5.0), and since sdd/sales-flows-rediseno slice 2 it owns the
    # seeded steps: a step has nowhere else to live. Its `type` also drives
    # the buyer-step gate, and what gets bootstrapped below.
    from app.api.sales_flow.application_defaults import seed_application_defaults
    from app.api.sales_flow.crud import sales_flows_crud
    from app.api.sales_flow.schemas import SalesFlowType

    default_flow = sales_flows_crud.get_default_flow(db, popup.id)
    if default_flow is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Popup was created without a sales flow",
        )

    # A door that sells directly skips the flow-owned application form
    # bootstrap. The gathering approval strategy was created independently;
    # ticketing steps are seeded for every first door.
    if default_flow.type == SalesFlowType.application.value:
        seed_application_defaults(db, popup=popup, flow=default_flow)
    seed_ticketing_steps_for_popup(
        db,
        popup_id=popup.id,
        tenant_id=popup.tenant_id,
        sales_flow_id=default_flow.id,
        flow_type=default_flow.type,
    )

    return PopupAdmin.model_validate(popup)


@router.patch("/{popup_id}", response_model=PopupAdmin)
def update_popup(
    popup_id: uuid.UUID,
    popup_in: PopupUpdate,
    db: TenantSession,
    current_user: CurrentOperatorJwtOnly,
) -> PopupAdmin:
    if {
        "sidebar_config",
        "theme_config",
    } & popup_in.model_fields_set and current_user.role not in {
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can customize the portal sidebar or theme",
        )

    popup = crud.get(db, popup_id)

    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    # A PATCH may send only one side of the range, so check it against the
    # value it leaves in place.
    fields_set = popup_in.model_fields_set
    try:
        validate_popup_date_range(
            popup_in.start_date if "start_date" in fields_set else popup.start_date,
            popup_in.end_date if "end_date" in fields_set else popup.end_date,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if popup_in.slug and popup_in.slug != popup.slug:
        existing = crud.get_by_slug(db, popup_in.slug)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A popup with this slug already exists in this tenant",
            )

    # A new API key is checked against SimpleFI before anything is written.
    try:
        (
            simplefi_account_changed,
            simplefi_account,
        ) = run_async(
            resolve_saved_simplefi_account,
            stored_key=popup.simplefi_api_key,
            new_key=popup_in.simplefi_api_key,
            key_in_request="simplefi_api_key" in fields_set,
            has_account=popup.simplefi_merchant_id is not None,
        )
    except SimpleFIAccountError as exc:
        raise simplefi_account_http_error(exc) from None

    # Snapshot status before update for cache invalidation hook (ADR-2, cache event #4)
    old_status = popup.status

    # `sale_type` is still accepted here, but it is a statement about the
    # DEFAULT FLOW's type. Nothing reads the popup column any more, so a change
    # that stopped at the column would be a change the product does not
    # honour: the form would show one thing and every buyer would get the
    # other. Compared against the flow, and applied to it below.
    door_to_retype = None
    if popup_in.sale_type is not None:
        current_door = _default_flow_or_404(db, popup.id)
        if popup_in.sale_type != current_door.type:
            approved_payments, _ = payments_crud.find_by_popup(
                db,
                popup.id,
                status_filter=PaymentStatus.APPROVED,
                limit=1,
            )
            if approved_payments:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        "The main way into this event cannot change "
                        "after an approved payment exists"
                    ),
                )
            door_to_retype = current_door

    # CDN image ingestion: rewrite external image URLs to CDN before commit.
    # Pattern B (async hook). Fail-open: any per-URL failure keeps the original URL.
    _svc = ImageIngestionService()
    if popup_in.image_url is not None:
        popup_in.image_url = run_async(
            _svc.ingest_url, popup_in.image_url, popup.tenant_id
        )
    if popup_in.icon_url is not None:
        popup_in.icon_url = run_async(
            _svc.ingest_url, popup_in.icon_url, popup.tenant_id
        )
    if popup_in.favicon_url is not None:
        popup_in.favicon_url = run_async(
            _svc.ingest_url, popup_in.favicon_url, popup.tenant_id
        )
    if popup_in.express_checkout_background is not None:
        popup_in.express_checkout_background = run_async(
            _svc.ingest_url, popup_in.express_checkout_background, popup.tenant_id
        )

    try:
        updated = crud.update(db, popup, popup_in, commit=False)
        if simplefi_account_changed:
            apply_simplefi_account(updated, simplefi_account)
            db.add(updated)

        if door_to_retype is not None:
            # The name follows the type while it is still the one we gave it. A
            # door the organiser named themselves keeps their name.
            if door_to_retype.name == default_flow_name(door_to_retype.type):
                door_to_retype.name = default_flow_name(popup_in.sale_type)
            door_to_retype.type = popup_in.sale_type
            db.add(door_to_retype)

        db.commit()
        db.refresh(updated)
    except IntegrityError as exc:
        db.rollback()
        if "uq_popups_tenant_slug" in str(getattr(exc, "orig", exc)):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A popup with this slug already exists in this tenant",
            )
        raise

    # Cache invalidation hook — ADR-2 cache event #4.
    # Lazy-open the main-platform DB session only on status transition so other
    # popup PATCH calls don't carry a second connection.
    if popup_in.status is not None and popup_in.status != old_status:
        from sqlmodel import Session  # noqa: PLC0415

        from app.api.tenant.models import Tenants  # noqa: PLC0415
        from app.core.dependencies.users import engine as main_engine  # noqa: PLC0415
        from app.core.redis import domain_cache  # noqa: PLC0415

        with Session(main_engine) as main_db:
            tenant_row = main_db.get(Tenants, updated.tenant_id)
            if (
                tenant_row is not None
                and tenant_row.landing_mode == LandingMode.checkout
                and tenant_row.custom_domain
            ):
                domain_cache.invalidate(tenant_row.custom_domain)

    return PopupAdmin.model_validate(updated)


@router.delete("/{popup_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_popup(
    popup_id: uuid.UUID,
    db: TenantSession,
    current_user: CurrentOperatorJwtOnly,
) -> None:
    popup = crud.get(db, popup_id)

    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )

    from app.api.audit_log.actor import actor_from_user
    from app.api.audit_log.constants import AuditAction, AuditEntityType
    from app.api.audit_log.crud import audit_logs_crud
    from app.api.base_field_config.crud import base_field_configs_crud
    from app.api.base_field_config.models import BaseFieldConfigs
    from app.api.form_field.crud import form_fields_crud
    from app.api.form_field.models import FormFields
    from app.api.form_section.crud import form_sections_crud

    popup_sections, _ = form_sections_crud.find_by_popup(
        db, popup_id=popup.id, limit=None
    )
    popup_fields = list(
        db.exec(select(FormFields).where(FormFields.popup_id == popup.id)).all()
    )
    popup_base_field_configs = list(
        db.exec(
            select(BaseFieldConfigs).where(BaseFieldConfigs.popup_id == popup.id)
        ).all()
    )

    audit_logs_crud.record(
        db,
        tenant_id=popup.tenant_id,
        actor=actor_from_user(current_user),
        action=AuditAction.POPUP_DELETED,
        entity_type=AuditEntityType.POPUP,
        entity_id=popup.id,
        entity_label=popup.name,
        popup_id=popup.id,
        details={
            "form_sections_deleted": len(popup_sections),
            "custom_fields_deleted": len(popup_fields),
            "base_fields_deleted": len(popup_base_field_configs),
        },
    )

    # Clean up translations for the popup and its child entities
    for field in popup_fields:
        delete_translations_for_entity(db, "form_field", field.id)
    for section in popup_sections:
        delete_translations_for_entity(db, "form_section", section.id)
    for product in popup.products:
        delete_translations_for_entity(db, "product", product.id)
    for group in popup.groups:
        delete_translations_for_entity(db, "group", group.id)
    delete_translations_for_entity(db, "popup", popup.id)

    for field_config in popup_base_field_configs:
        base_field_configs_crud.delete(db, field_config)
    for field in popup_fields:
        form_fields_crud.delete(db, field)

    crud.delete(db, popup)


@router.get("/portal/list", response_model=list[PopupPublic])
def list_portal_popups(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    accept_language: Annotated[str | None, Header(alias="Accept-Language")] = None,
) -> list[PopupPublic]:
    """List popups visible to the current human in the Portal.

    Open popups are visible to everyone in the tenant. Ended popups (recap
    mode: stored as ended, or active and past their last day) are visible only
    to humans who participated, resolved via the same access ladder used by
    the passes/events gates.
    """
    from app.api.application.crud import applications_crud  # noqa: PLC0415

    active_popups = crud.list_portal_popups(db, ended=False, limit=100)
    ended_popups = crud.list_portal_popups(db, ended=True, limit=100)
    access = applications_crud.resolve_popups_access(
        db, current_human.id, [p.id for p in ended_popups]
    )
    participated_ended = [p for p in ended_popups if access[p.id].allowed]
    popups = list(active_popups) + participated_ended

    # Popup-scoped API keys only ever see their own popup.
    if is_popup_scoped_api_key(token_payload):
        popups = [p for p in popups if p.id == token_payload.popup_id]

    lang = parse_accept_language(accept_language)
    if lang is None:
        models = [PopupPublic.model_validate(p) for p in popups]
        _with_events_enabled(db, popups, models, current_human.id)
        return _with_flow_kinds(db, popups, _with_timezones(db, popups, models))

    popup_ids = [p.id for p in popups]
    translations_map = get_translations_bulk(db, "popup", popup_ids, lang)

    results = []
    for p in popups:
        data = PopupPublic.model_validate(p).model_dump()
        data = apply_translation_overlay(
            data, translations_map.get(p.id), TRANSLATABLE_FIELDS["popup"]
        )
        results.append(PopupPublic.model_validate(data))
    _with_events_enabled(db, popups, results, current_human.id)
    return _with_flow_kinds(db, popups, _with_timezones(db, popups, results))


@router.get(
    "/portal/{slug}/home",
    response_model=PopupHomePublic,
    responses={status.HTTP_304_NOT_MODIFIED: {"description": "Not modified"}},
)
def get_portal_popup_home(
    slug: str,
    response: Response,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    if_none_match: Annotated[str | None, Header(alias="If-None-Match")] = None,
) -> PopupHomePublic | Response:
    """Return only a published home document, never an admin draft."""
    from app.api.popup.home import get_accessible_home

    popup, home = get_accessible_home(
        db, slug, current_human.tenant_id, current_human.id
    )
    ensure_api_key_popup(token_payload, popup.id)

    etag = f'"{home.version}"'
    cache_control = "private, max-age=0, must-revalidate"
    if if_none_match == etag:
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={"ETag": etag, "Cache-Control": cache_control},
        )
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = cache_control
    return PopupHomePublic(
        html=home.html,
        version=home.version,
        updated_at=home.updated_at,
    )


@router.get("/portal/{slug}", response_model=PopupPublic)
def get_portal_popup(
    slug: str,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    accept_language: Annotated[str | None, Header(alias="Accept-Language")] = None,
) -> PopupPublic:
    """Get a popup by slug (Portal). Ended popups are served only to participants."""
    from app.api.application.crud import applications_crud  # noqa: PLC0415

    popup = crud.get_by_slug(db, slug)

    if not popup or popup.status not in (PopupStatus.active, PopupStatus.ended):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event not found",
        )
    ensure_api_key_popup(token_payload, popup.id)

    if is_popup_ended(popup):
        access = applications_crud.resolve_popup_access(db, current_human.id, popup.id)
        if not access.allowed:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event not found",
            )

    model = PopupPublic.model_validate(popup)

    lang = parse_accept_language(accept_language)
    if lang is not None:
        translation = get_translations_for_entity(db, "popup", popup.id, lang)
        data = apply_translation_overlay(
            model.model_dump(), translation, TRANSLATABLE_FIELDS["popup"]
        )
        model = PopupPublic.model_validate(data)

    # Stamped after the overlay, so a round trip through model_dump cannot
    # quietly reset the flags to their defaults.
    _with_events_enabled(db, [popup], [model], current_human.id)
    return _with_flow_kinds(db, [popup], _with_timezones(db, [popup], [model]))[0]


def _popup_theme(
    popup_id: uuid.UUID,
    request: Request,
    _: CurrentAdmin,
    db: TenantSession,
    main_db: SessionDep,
) -> ThemeEditor:
    popup = db.get(Popups, popup_id, with_for_update=request.method != "GET")
    if popup is None:
        raise HTTPException(status_code=404, detail="Popup not found")
    return ThemeEditor(db, popup, (published_tenant_theme(main_db, popup.tenant_id),))


PopupTheme = Annotated[ThemeEditor, Depends(_popup_theme)]


@router.get("/{popup_id}/theme")
def get_popup_theme(editor: PopupTheme) -> ThemeStateResponse:
    return editor.state()


@router.put("/{popup_id}/theme/draft")
def save_popup_theme_draft(
    body: ThemeDraftUpdate, editor: PopupTheme
) -> ThemeStateResponse:
    return editor.save_draft(body.theme_config)


@router.post("/{popup_id}/theme/publish")
def publish_popup_theme(editor: PopupTheme) -> ThemeStateResponse:
    return editor.publish()


@router.delete("/{popup_id}/theme/draft")
def discard_popup_theme_draft(editor: PopupTheme) -> ThemeStateResponse:
    return editor.save_draft(None)
