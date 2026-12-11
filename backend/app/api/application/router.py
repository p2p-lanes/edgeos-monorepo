import csv
import io
import uuid
from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from loguru import logger

from app.api.application import crud
from app.api.application.directory_access import ensure_directory_viewer
from app.api.application.directory_cache import directory_cache
from app.api.application.history_crud import build_previous_applications
from app.api.application.models import ApplicationComment, Applications
from app.api.application.schemas import (
    AdminGrantTicketsRequest,
    AdminGrantTicketsResponse,
    ApplicantParticipation,
    ApplicationAccessSource,
    ApplicationAdminCreate,
    ApplicationCommentCreate,
    ApplicationCommentPublic,
    ApplicationCommentUpdate,
    ApplicationCreate,
    ApplicationGroupCount,
    ApplicationPortalPublic,
    ApplicationPublic,
    ApplicationReviewerOption,
    ApplicationReviewerVote,
    ApplicationStatus,
    ApplicationUpdate,
    AttendeeInfo,
    AttendeesDirectoryEntry,
    CompanionParticipation,
    DetachCompanionRequest,
    DirectoryProduct,
    DirectoryValuesUpdate,
    GrantCreditRequest,
    GrantCreditResponse,
    NoParticipation,
    ParticipationResponse,
    PopupAccessResponse,
    PreviousApplicationSummary,
    ScholarshipDecisionRequest,
    ScholarshipStatus,
    parse_application_filters,
)
from app.api.application_review.crud import (
    application_review_skips_crud,
    application_reviews_crud,
)
from app.api.attendee.schemas import (
    AttendeeCreate,
    AttendeePublic,
    AttendeePurchases,
    AttendeeUpdate,
    AttendeeWithTickets,
)
from app.api.popup.guards import CallerToken, ensure_api_key_popup
from app.api.shared.enums import UserRole
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.core.config import settings
from app.core.dependencies.users import (
    AdminOrApiKey_ApplicationsRead,
    AdminOrApiKey_ApplicationsWrite,
    AdminOrApiKeySession_ApplicationsRead,
    AdminOrApiKeySession_ApplicationsWrite,
    CurrentAdmin,
    CurrentHuman,
    CurrentOperator,
    HumanTenantSession,
    SessionDep,
    TenantSession,
    UserOrApiKey_ApplicationsRead,
    UserOrApiKeySession_ApplicationsRead,
    needs,
)
from app.services.email_helpers import send_application_status_email

router = APIRouter(prefix="/applications", tags=["applications"])

# Portal router — separate prefix for the access endpoint
portal_router = APIRouter(prefix="/portal", tags=["portal"])

REVIEWER_FILTER_GROUPING_CONFLICT_DETAIL = (
    "Cannot group by Reviewed by while a Reviewed by filter is active."
)


def _get_reviewer_identities(
    control_db,
    reviewer_ids: list[uuid.UUID],
) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """Fetch reviewer (full_name, email) via the control-plane session.

    Reviewers are Users, which live in the main DB (not the tenant DB), so we
    read them through the main-engine session (``control_db``), not the tenant
    session. One batched query for the whole page.
    """
    if not reviewer_ids:
        return {}

    from sqlmodel import select

    from app.api.user.models import Users

    id_col = Users.id  # ty:ignore[invalid-assignment]
    users = control_db.exec(select(Users).where(id_col.in_(reviewer_ids))).all()
    return {user.id: (user.full_name, user.email) for user in users}


def _build_application_public(
    application,
    review_decision=None,
    referred_by_name=None,
    access_sources=None,
    reviewers=None,
    comment_count=0,
    skipped_by_me=False,
    my_skip_reason: str | None = None,
) -> ApplicationPublic:
    """Build ApplicationPublic with attendees and products."""
    from app.api.attendee.schemas import AttendeeProductPublic

    attendees = []
    for a in application.attendees:
        # AttendeePublic.products is list[AttendeeProductPublic] — one entry per
        # ticket (per AttendeeProducts row), each carrying its own check_in_code,
        # payment_id, and requires_check_in.
        ticket_products = [
            AttendeeProductPublic(
                id=ap.id,
                attendee_id=ap.attendee_id,
                product_id=ap.product_id,
                check_in_code=ap.check_in_code,
                payment_id=ap.payment_id,
                requires_check_in=ap.product.requires_check_in if ap.product else False,
                purchase_metadata=ap.purchase_metadata,
            )
            for ap in a.attendee_products
            if ap.attendee_id is not None
            and ap.revoked_at is None
            and ap.product_category_snapshot == "ticket"
        ]
        # Build the base dict from scalar ORM columns only — do NOT call
        # AttendeePublic.model_validate(a) because it triggers ORM property
        # traversal of attendee.products (a @property returning Products rows),
        # which fails Pydantic coercion into AttendeeProductPublic[].
        attendee_data = AttendeePublic(
            id=a.id,
            tenant_id=a.tenant_id,
            application_id=a.application_id,
            popup_id=a.popup_id,
            human_id=a.human_id,
            name=a.name,
            category=a.category,
            email=a.email,
            gender=a.gender,
            poap_url=a.poap_url,
            created_at=getattr(a, "created_at", None),
            updated_at=getattr(a, "updated_at", None),
            products=ticket_products,
        )
        attendees.append(attendee_data)

    # Build ApplicationPublic explicitly. Calling model_validate(application)
    # would trigger recursive coercion of `attendees` → AttendeePublic, which
    # in turn reads the Attendees.products @property (returning Products rows)
    # and fails Pydantic validation into AttendeeProductPublic[].
    from app.api.human.schemas import HumanPublic

    app_public = ApplicationPublic(
        id=application.id,
        tenant_id=application.tenant_id,
        popup_id=application.popup_id,
        human_id=application.human_id,
        group_id=application.group_id,
        sales_flow_id=application.sales_flow_id,
        referral=application.referral,
        invite_id=application.invite_id,
        referral_id=application.referral_id,
        referred_by_name=referred_by_name,
        access_sources=access_sources or [],
        status=application.status,
        custom_fields=application.custom_fields or {},
        custom_fields_schema=application.custom_fields_schema,
        credit=application.credit,
        submitted_at=application.submitted_at,
        accepted_at=application.accepted_at,
        created_at=getattr(application, "created_at", None),
        updated_at=getattr(application, "updated_at", None),
        scholarship_request=application.scholarship_request,
        scholarship_details=application.scholarship_details,
        scholarship_video_url=application.scholarship_video_url,
        scholarship_status=application.scholarship_status,
        discount_percentage=application.discount_percentage,
        incentive_amount=application.incentive_amount,
        incentive_currency=application.incentive_currency,
        human=HumanPublic.model_validate(application.human)
        if application.human
        else None,
        attendees=attendees,
        red_flag=application.red_flag,
        review_decision=review_decision,
        review_count=len(reviewers) if reviewers is not None else 0,
        reviewers=reviewers or [],
        comment_count=comment_count,
        skipped_by_me=skipped_by_me,
        my_skip_reason=my_skip_reason,
    )
    return app_public


def _build_application_portal_public(
    application: Applications,
) -> ApplicationPortalPublic:
    """Project through the portal allowlist, including nested human/attendee data."""
    return ApplicationPortalPublic.model_validate(
        _build_application_public(application).model_dump()
    )


@router.get("", response_model=ListModel[ApplicationPublic])
def list_applications(
    db: AdminOrApiKeySession_ApplicationsRead,
    current_user: AdminOrApiKey_ApplicationsRead,
    control_db: SessionDep,
    popup_id: uuid.UUID | None = None,
    human_id: uuid.UUID | None = None,
    reviewed_by: uuid.UUID | None = None,
    status_filter: ApplicationStatus | None = None,
    search: str | None = None,
    filters: str | None = None,
    group_by: str | None = None,
    group_value: str | None = None,
    sub_group_by: str | None = None,
    sub_group_value: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[ApplicationPublic]:
    """List applications with optional filters (BO only).

    ``filters`` is a JSON filter group:
    ``{"match": "all"|"any", "conditions": [{"field", "op", "value"}]}``.
    It only applies to the popup_id listing and is combined (AND) with the
    legacy status_filter/search/reviewed_by params. The virtual fields
    ``skipped_by_me`` and ``reviewed_by_me`` (op ``eq``, boolean value)
    resolve against the calling user's own skips and reviews. The
    ``reviewed_by`` field (ops ``eq``/``neq``, reviewer user id as UUID
    string) matches applications reviewed (or not) by that reviewer.
    ``review_decision`` (ops ``eq``/``neq``) matches at least one review
    with the selected vote: ``strong_yes``, ``yes``, ``no``, or ``strong_no``.
    Under ``match=all``, positive ``reviewed_by``/``reviewed_by_me`` filters
    scope votes to each selected reviewer, matching the same review row.
    Otherwise votes may come from any reviewer. ``neq`` excludes matching
    votes within that scope. Under ``match=any``, conditions are independent.

    ``group_by``/``group_value`` scope the list to one bucket of a grouped
    view (same whitelist and NULL/empty collapsing as the group-counts
    endpoint); ``sub_group_by``/``sub_group_value`` narrow it to one
    subgroup bucket. Scopes are ANDed with everything else, so they stay
    correct even when ``filters`` uses match=any. With a group field set and
    no value, the NULL bucket is returned; a value without its field is
    ignored.
    """
    if sub_group_by is not None and sub_group_by == group_by:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The subgroup field must be different from the group field.",
        )
    parsed_filters = parse_application_filters(filters)
    if popup_id:
        applications, total = crud.applications_crud.find_by_popup(
            db,
            popup_id=popup_id,
            skip=skip,
            limit=limit,
            status_filter=status_filter,
            search=search,
            reviewed_by=reviewed_by,
            filters=parsed_filters,
            reviewer_id=getattr(current_user, "id", None),
            group_by=group_by,
            group_value=group_value,
            sub_group_by=sub_group_by,
            sub_group_value=sub_group_value,
        )
    elif human_id:
        applications, total = crud.applications_crud.find_by_human(
            db, human_id=human_id, skip=skip, limit=limit
        )
    else:
        applications, total = crud.applications_crud.find_for_listing(
            db, skip=skip, limit=limit
        )

    review_decisions = (
        application_reviews_crud.get_decisions_by_reviewer_for_applications(
            db,
            reviewed_by,
            [application.id for application in applications],
        )
        if reviewed_by
        else {}
    )

    # Reviewer names live in the main DB; comment counts on the human (tenant
    # DB). Resolve both in one batched query each to keep the list N+1-free.
    reviewer_identities = _get_reviewer_identities(
        control_db,
        list(
            {r.reviewer_id for application in applications for r in application.reviews}
        ),
    )
    # Application comments are tenant-scoped (RLS), read through the same tenant
    # session as the applications. One batched query keeps the list N+1-free.
    comment_counts = crud.applications_crud.count_active_comments_by_applications(
        db, [application.id for application in applications]
    )

    # Current user's own skips for this page; API keys resolve to a user too,
    # so the id is always present — guard anyway for identity-less callers.
    current_user_id = getattr(current_user, "id", None)
    skip_reasons = (
        application_review_skips_crud.get_skip_reasons_by_application(
            db, [application.id for application in applications], current_user_id
        )
        if current_user_id
        else {}
    )

    results = [
        _build_application_public(
            application,
            review_decision=review_decisions.get(application.id),
            reviewers=[
                ApplicationReviewerVote(
                    reviewer_id=r.reviewer_id,
                    reviewer_full_name=reviewer_identities.get(
                        r.reviewer_id, (None, None)
                    )[0],
                    reviewer_email=reviewer_identities.get(r.reviewer_id, (None, None))[
                        1
                    ],
                    decision=r.decision,
                )
                for r in application.reviews
            ],
            comment_count=comment_counts.get(application.id, 0),
            skipped_by_me=application.id in skip_reasons,
            my_skip_reason=skip_reasons.get(application.id),
        )
        for application in applications
    ]

    return ListModel[ApplicationPublic](
        results=results,
        paging=Paging(offset=skip, limit=limit, total=total),
    )


# NOTE: declared before /{application_id} so "group-counts" is never
# captured as an application id.
@router.get("/group-counts", response_model=list[ApplicationGroupCount])
async def get_application_group_counts(
    db: AdminOrApiKeySession_ApplicationsRead,
    current_user: AdminOrApiKey_ApplicationsRead,
    popup_id: uuid.UUID,
    group_by: str,
    filters: str | None = None,
    search: str | None = None,
    parent_group_by: str | None = None,
    parent_group_value: str | None = None,
) -> list[ApplicationGroupCount]:
    """Count a popup's applications grouped by one field (BO only).

    ``group_by`` accepts ``status``, ``scholarship_status``, ``reviewed_by``,
    ``gender``, ``age``, or ``custom.<field_name>``. ``filters`` and
    ``search`` behave exactly like the list endpoint. For ``reviewed_by``, a
    non-null bucket identifies applications reviewed by that user and the
    null bucket contains applications with no reviews. Other fields collapse
    NULL and empty values into one bucket. Rows are ordered by count
    descending.

    ``parent_group_by``/``parent_group_value`` scope the counts to one
    bucket of an outer grouped view (subgrouped views count within each
    expanded parent group). With ``parent_group_by`` set and no value, the
    parent NULL bucket is used.
    """
    if parent_group_by is not None and parent_group_by == group_by:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The subgroup field must be different from the group field.",
        )
    parsed_filters = parse_application_filters(filters)
    has_reviewer_filter = parsed_filters and any(
        condition.field == "reviewed_by" for condition in parsed_filters.conditions
    )
    if has_reviewer_filter and (
        group_by == "reviewed_by" or parent_group_by == "reviewed_by"
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=REVIEWER_FILTER_GROUPING_CONFLICT_DETAIL,
        )
    rows = crud.applications_crud.count_by_group(
        db,
        popup_id=popup_id,
        group_by=group_by,
        search=search,
        filters=parsed_filters,
        reviewer_id=getattr(current_user, "id", None),
        parent_group_by=parent_group_by,
        parent_group_value=parent_group_value,
    )
    return [
        ApplicationGroupCount(
            value=str(value) if value is not None else None,
            count=count,
        )
        for value, count in rows
    ]


@router.get("/reviewers", response_model=list[ApplicationReviewerOption])
async def list_application_reviewers(
    popup_id: uuid.UUID,
    db: AdminOrApiKeySession_ApplicationsRead,
    _: AdminOrApiKey_ApplicationsRead,
    control_db: SessionDep,
) -> list[ApplicationReviewerOption]:
    """List configured reviewers (popup and flow tiers) and past review submitters."""
    reviewer_ids = crud.applications_crud.reviewer_ids_by_popup(db, popup_id)
    identities = _get_reviewer_identities(control_db, reviewer_ids)
    return sorted(
        (
            ApplicationReviewerOption(
                id=reviewer_id,
                full_name=identities.get(reviewer_id, (None, None))[0],
                email=identities.get(reviewer_id, (None, None))[1],
            )
            for reviewer_id in reviewer_ids
        ),
        key=lambda reviewer: (
            reviewer.full_name or reviewer.email or str(reviewer.id)
        ).lower(),
    )


@router.post("", response_model=ApplicationPublic, status_code=status.HTTP_201_CREATED)
async def create_application_admin(
    app_in: ApplicationAdminCreate,
    db: AdminOrApiKeySession_ApplicationsWrite,
    current_user: AdminOrApiKey_ApplicationsWrite,
) -> ApplicationPublic:
    """Create an application as admin (BO only - superadmin for testing).

    This endpoint allows creating applications on behalf of users.
    A Human record will be found or created based on the email.
    """

    # For now, only superadmins can create applications via backoffice
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superadmins can create applications via backoffice",
        )

    # Get tenant_id from current user or popup
    if current_user.tenant_id:
        tenant_id = current_user.tenant_id
    else:
        # Superadmin - get tenant from popup
        from app.api.popup.crud import popups_crud

        popup = popups_crud.get(db, app_in.popup_id)
        if not popup:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Popup not found",
            )
        tenant_id = popup.tenant_id

    application = crud.applications_crud.create_admin(
        db,
        app_data=app_in,
        tenant_id=tenant_id,
    )

    if application.human:
        await send_application_status_email(application, application.human, db)

    return _build_application_public(application)


@router.post(
    "/admin/grant-tickets",
    response_model=AdminGrantTicketsResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Admin bulk-grant of free tickets",
)
async def grant_tickets_admin(
    payload: AdminGrantTicketsRequest,
    db: AdminOrApiKeySession_ApplicationsWrite,
    current_user: AdminOrApiKey_ApplicationsWrite,
) -> AdminGrantTicketsResponse:
    """Assign products directly to people, without payments or applications.

    The batch, stock changes and audit entries are committed atomically.
    Manual assignments have no sales-flow provenance.
    """
    from app.api.attendee.crud import attendees_crud
    from app.api.audit_log.actor import actor_from_user

    try:
        granted = attendees_crud.grant_products_to_people(
            db,
            popup_id=payload.popup_id,
            people=payload.people,
            actor=actor_from_user(current_user),
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Admin grant-tickets batch failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to grant tickets",
        )

    return AdminGrantTicketsResponse(granted=granted)


@router.get("/{application_id}", response_model=ApplicationPublic)
async def get_application(
    application_id: uuid.UUID,
    db: AdminOrApiKeySession_ApplicationsRead,
    current_user: AdminOrApiKey_ApplicationsRead,
) -> ApplicationPublic:
    """Get a single application (BO only)."""
    application = crud.applications_crud.get(db, application_id)

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    # Resolve the referrer's display name (referral_id → referral →
    # referrer_human_id → human) so the BO can show "Referred by ...".
    referred_by_name = None
    access_sources: list[ApplicationAccessSource] = []
    if application.group_id:
        from app.api.group.crud import groups_crud

        group = groups_crud.get(db, application.group_id)
        if group:
            access_sources.append(
                ApplicationAccessSource(kind="group", id=group.id, label=group.name)
            )

    if application.invite_id or application.referral_id:
        from app.api.invite.crud import invites_crud

        if application.invite_id:
            invite = invites_crud.get(db, application.invite_id)
            if invite:
                access_sources.append(
                    ApplicationAccessSource(
                        kind="invite", id=invite.id, label=invite.token
                    )
                )

    if application.referral_id:
        from app.api.human.crud import humans_crud

        referral = invites_crud.get(db, application.referral_id)
        if referral:
            access_sources.append(
                ApplicationAccessSource(
                    kind="referral", id=referral.id, label=referral.token
                )
            )
        if referral and referral.referrer_human_id:
            referrer = humans_crud.get(db, referral.referrer_human_id)
            if referrer:
                referred_by_name = (
                    f"{referrer.first_name or ''} {referrer.last_name or ''}".strip()
                    or referrer.email
                )

    comment_count = len(crud.applications_crud.list_comments(db, application_id))

    current_user_id = getattr(current_user, "id", None)
    my_skip = (
        application_review_skips_crud.get_by_application_reviewer(
            db, application_id, current_user_id
        )
        if current_user_id
        else None
    )
    return _build_application_public(
        application,
        referred_by_name=referred_by_name,
        access_sources=access_sources,
        comment_count=comment_count,
        skipped_by_me=my_skip is not None,
        my_skip_reason=my_skip.reason if my_skip else None,
    )


@router.get(
    "/{application_id}/previous",
    response_model=list[PreviousApplicationSummary],
    summary="List this applicant's applications to other popups",
)
async def list_previous_applications(
    application_id: uuid.UUID,
    db: AdminOrApiKeySession_ApplicationsRead,
) -> list[PreviousApplicationSummary]:
    """List the same human's applications to the tenant's other popups (BO only).

    Each entry carries the popup name, the application status, how many tickets
    were purchased, and the approved spend — the history a reviewer needs to
    judge a repeat applicant. Newest first, every status included.

    Not paginated: one person applies to a handful of popups at most.
    """
    application = crud.applications_crud.get(db, application_id)

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    return build_previous_applications(
        db,
        human_id=application.human_id,
        exclude_popup_id=application.popup_id,
    )


@router.post(
    "/{application_id}/credit",
    response_model=GrantCreditResponse,
    summary="Grant credit to an application",
)
async def grant_application_credit(
    application_id: uuid.UUID,
    payload: GrantCreditRequest,
    db: TenantSession,
    current_user: CurrentAdmin,
) -> GrantCreditResponse:
    """Grant credit to a specific application (BO admin JWT only, no API keys).

    Calls the central adjust_application_credit helper — the only writer of
    application.credit — with source=manual and the authenticated admin as actor.
    Returns the updated credit balance.
    """
    from app.api.audit_log.actor import actor_from_user
    from app.api.audit_log.constants import AuditAction
    from app.api.payment.crud import adjust_application_credit

    application = crud.applications_crud.get(db, application_id)
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    if application.status != ApplicationStatus.ACCEPTED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credit can only be granted to an accepted application.",
        )

    new_balance = adjust_application_credit(
        db,
        application,
        payload.amount,
        kind=AuditAction.CREDIT_GRANTED,
        source="manual",
        actor=actor_from_user(current_user),
        note=payload.note,
    )
    db.commit()

    return GrantCreditResponse(application_id=application_id, credit=new_balance)


@router.get(
    "/my/applications",
    response_model=ListModel[ApplicationPortalPublic],
    summary="List your applications",
    dependencies=[needs("portal:applications:read")],
)
async def list_my_applications(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[ApplicationPortalPublic]:
    """List applications for the current human (Portal)."""
    applications, total = crud.applications_crud.find_by_human(
        db, human_id=current_human.id, skip=skip, limit=limit
    )

    results = [_build_application_portal_public(a) for a in applications]

    return ListModel[ApplicationPortalPublic](
        results=results,
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get(
    "/my/tickets",
    response_model=list[AttendeeWithTickets],
    summary="List your tickets",
    dependencies=[needs("portal:applications:read")],
)
def list_my_tickets(
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> list[AttendeeWithTickets]:
    """List all tickets for the current human (Portal).

    Returns all attendee records linked to this human, including:
    - Attendees from applications they submitted (main attendee)
    - Attendees created by others with their email (e.g., spouse tickets)

    Each attendee includes their check-in code and purchased products.
    """
    from app.api.attendee.crud import attendees_crud
    from app.api.attendee.schemas import TicketProduct

    attendees, _ = attendees_crud.find_by_human(
        db, human_id=current_human.id, limit=1000
    )

    results = []
    for attendee in attendees:
        # Use the direct Attendees→Popups relationship so this works for both
        # application-linked attendees (application_id IS NOT NULL) and direct-sale
        # attendees (application_id IS NULL). The attendee.application path would
        # raise AttributeError for direct-sale attendees.
        popup = attendee.popup

        # Build product list — group ticket rows by product_id and count.
        ticket_units = [
            ap
            for ap in attendee.attendee_products
            if ap.attendee_id is not None
            and ap.revoked_at is None
            and ap.product_category_snapshot == "ticket"
        ]
        counts = Counter(ap.product_id for ap in ticket_units)
        seen = {ap.product_id: ap.product for ap in ticket_units}
        products = [
            TicketProduct(
                name=seen[pid].name,
                category=seen[pid].category,
                quantity=qty,
            )
            for pid, qty in counts.items()
        ]

        results.append(
            AttendeeWithTickets(
                id=attendee.id,
                name=attendee.name,
                email=attendee.email,
                category=attendee.category,
                popup_id=popup.id,
                popup_name=popup.name,
                popup_slug=popup.slug,
                products=products,
            )
        )

    return results


@router.get(
    "/my/participation/{popup_id}",
    response_model=ParticipationResponse,
    summary="Get your participation in a popup",
    dependencies=[needs("portal:applications:read")],
)
async def get_my_participation(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ParticipationResponse:
    """Get participation status for the current human in a popup (Portal).

    Returns a discriminated union:
    - "applicant" if the human has an application for this popup
    - "companion" if the human is an attendee on someone else's application
    - "none" if the human has no participation
    """
    # 1. Check if human is the main applicant
    application = crud.applications_crud.get_by_human_popup(
        db, human_id=current_human.id, popup_id=popup_id
    )
    if application:
        return ApplicantParticipation(
            application_id=application.id,
            status=application.status,
        )

    # 2. Check if human is a companion on someone else's application
    from app.api.attendee.crud import attendees_crud
    from app.api.check_in.crud import get_last_scan_by_tickets

    attendee = attendees_crud.find_companion_for_popup(
        db, human_id=current_human.id, popup_id=popup_id
    )
    if attendee:
        from app.api.application.schemas import AttendeeTicketInfo

        host_human = attendee.application.human if attendee.application else None
        # Single aggregation across all of this companion's tickets so the
        # portal can flag already-scanned QR codes without N+1 lookups —
        # matches the pattern used for the main applicant pass view.
        ticket_ids = [ap.id for ap in attendee.attendee_products]
        last_scan_by_ticket = get_last_scan_by_tickets(db, ticket_ids)
        return CompanionParticipation(
            attendee=AttendeeInfo(
                id=attendee.id,
                name=attendee.name,
                category=attendee.category,
                tickets=[
                    AttendeeTicketInfo(
                        id=ap.id,
                        check_in_code=ap.check_in_code,
                        product_name=ap.product.name if ap.product else None,
                        product_category=ap.product.category if ap.product else None,
                        requires_check_in=(
                            ap.product.requires_check_in if ap.product else False
                        ),
                        last_scan_at=last_scan_by_ticket.get(ap.id),
                    )
                    for ap in attendee.attendee_products
                ],
            ),
            application_status=attendee.application.status,
            owner_email=host_human.email if host_human else None,
        )

    # 3. No participation
    return NoParticipation()


@router.get(
    "/my/{popup_id}/purchases",
    response_model=list[AttendeePurchases],
    summary="List your purchases for a popup",
    dependencies=[needs("portal:applications:read")],
)
async def get_my_purchases(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> list[AttendeePurchases]:
    """Get purchased products grouped by attendee for a popup (Portal)."""
    from app.api.attendee.crud import attendees_crud
    from app.api.product.schemas import ProductWithQuantity

    attendees = attendees_crud.find_purchases_by_human_popup(
        db,
        human_id=current_human.id,
        popup_id=popup_id,
        tenant_id=current_human.tenant_id,
    )

    results = []
    for attendee in attendees:
        # Ownership is defined by active product units, independently of payment
        # history. Keep this explicit even though the CRUD loader applies the same
        # criterion, so a previously-loaded relationship cannot leak revoked units.
        active_units = [
            unit for unit in attendee.attendee_products if unit.revoked_at is None
        ]
        # Each AttendeeProducts row is one unit — group by product_id and count.
        counts = Counter(unit.product_id for unit in active_units)
        seen = {unit.product_id: unit.product for unit in active_units}
        products = []
        for pid, qty in counts.items():
            product = ProductWithQuantity.model_validate(seen[pid])
            product.quantity = qty
            products.append(product)

        results.append(
            AttendeePurchases(
                attendee_id=attendee.id,
                attendee_name=attendee.name,
                attendee_category=attendee.category,
                products=products,
            )
        )

    return results


@router.get(
    "/my/{popup_id}",
    response_model=ApplicationPortalPublic,
    summary="Get your application for a popup",
    dependencies=[needs("portal:applications:read")],
)
async def get_my_application(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    primary_flow_only: bool = False,
) -> ApplicationPortalPublic:
    """Get current human's application for a popup (Portal).

    With primary_flow_only, return only the application in the popup's primary
    sales flow. Missing primary applications return 404, never another flow.
    """
    if primary_flow_only:
        application = crud.applications_crud.get_by_human_primary_flow(
            db, human_id=current_human.id, popup_id=popup_id
        )
    else:
        application = crud.applications_crud.get_by_human_popup(
            db, human_id=current_human.id, popup_id=popup_id
        )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    return _build_application_portal_public(application)


def _host_paid_for_any(db, attendee_products) -> bool:
    """Whether any of these tickets was paid through an application.

    A ticket bought through the host's application is the host's money, and
    unwinding that is a support decision. A ticket whose payment carries no
    application is this person's own — a direct purchase, or a grant made
    straight to them. A ticket with no payment at all says nothing about who
    paid, so it counts as the host's.
    """
    from sqlmodel import select

    from app.api.payment.models import Payments

    payment_ids = {ap.payment_id for ap in attendee_products}
    if None in payment_ids:
        return True
    return (
        db.exec(
            select(Payments.id)
            .where(
                Payments.id.in_(payment_ids),  # type: ignore[union-attr]
                Payments.application_id.is_not(None),  # type: ignore[union-attr]
            )
            .limit(1)
        ).first()
        is not None
    )


@router.post(
    "/my/detach-companion",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Detach yourself as a companion from another application",
    responses={
        409: {
            "description": (
                "The host paid for tickets on this attendee. Detach blocked; "
                "route to support."
            ),
        },
    },
    dependencies=[needs("portal:applications:write")],
)
async def detach_companion(
    body: DetachCompanionRequest,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> None:
    """Remove the current human from being a companion on another applicant's
    application for the given popup.

    Used by the portal when a human arrives at a group invite link but is
    already an attendee on someone else's application — they choose to switch
    to their own application via the group invite.

    Idempotent: returns 204 when the human is not actually a companion.

    A row carrying tickets the person paid for themselves is detached rather
    than deleted, so those passes survive the move. Returns 409 when the host
    paid for any of them — that is a money decision for support, not for a
    checkout button.
    """
    from app.api.attendee.crud import attendees_crud
    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable

    ensure_popup_writable(popups_crud.get(db, body.popup_id))

    companion = attendees_crud.find_companion_for_popup(
        db, human_id=current_human.id, popup_id=body.popup_id
    )
    if not companion:
        return  # idempotent no-op

    host_application = companion.application

    if companion.attendee_products and _host_paid_for_any(
        db, companion.attendee_products
    ):
        host_human = host_application.human if host_application else None
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "tickets_already_purchased",
                "owner_email": host_human.email if host_human else None,
                "message": (
                    "Tickets have already been purchased for you on this "
                    "application. Contact support to resolve."
                ),
            },
        )

    if companion.attendee_products:
        # Every ticket on the row is theirs — bought or granted with no
        # application behind it. Deleting the row would delete passes they
        # paid for, so the row leaves the party instead and travels with them.
        # Their own application adopts it when they file one.
        companion.application_id = None
        db.add(companion)
    else:
        db.delete(companion)
    if host_application:
        crud.applications_crud.create_snapshot(
            db, host_application, "companion_detached"
        )
    db.commit()


@router.post(
    "/my",
    response_model=ApplicationPortalPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Create your application",
    dependencies=[needs("portal:applications:write")],
)
async def create_my_application(
    app_in: ApplicationCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ApplicationPortalPublic:
    """Create an application for the current human (Portal)."""
    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable
    from app.api.sales_flow.crud import sales_flows_crud
    from app.api.sales_flow.resolver import config_for  # noqa: PLC0415

    ensure_popup_writable(popups_crud.get(db, app_in.popup_id))

    # One application per person PER FLOW, not per popup. `sales_flow_id`
    # (e.g. from the portal FlowPicker) targets an explicit non-default flow
    # — validated for ownership and type=application by
    # `resolve_target_flow_id`, which raises 404 for an invalid one. Omitted
    # means the popup's default flow.
    if app_in.referral_id is not None:
        from app.api.invite.crud import invites_crud

        referral = invites_crud.get_portal_created(db, app_in.referral_id)
        if referral is None or referral.popup_id != app_in.popup_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Referral not found"
            )
        if (
            app_in.sales_flow_id is not None
            and app_in.sales_flow_id != referral.sales_flow_id
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This referral opens a different sales flow",
            )
        # Omitted flow ids on older clients still land in the link's own flow.
        app_in = app_in.model_copy(update={"sales_flow_id": referral.sales_flow_id})

    flow_id = crud.applications_crud.resolve_target_flow_id(
        db, app_in.popup_id, app_in.sales_flow_id
    )
    existing = crud.applications_crud.get_by_human_flow(
        db, human_id=current_human.id, sales_flow_id=flow_id
    )
    if existing:
        # Wording: the portal string-matches "already have an application"
        # (useCheckoutState.ts:199) to recover the existing-application
        # state — that substring is preserved verbatim in BOTH branches.
        # "for this sales flow" only surfaces once a non-default flow was
        # targeted (a portal-facing concept via the FlowPicker); the
        # single-flow-per-popup case keeps the jargon-free wording.
        target_flow = sales_flows_crud.get(db, flow_id)
        detail = (
            "You already have an application for this sales flow"
            if target_flow is not None and not target_flow.is_default
            else "You already have an application for this popup"
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    # Check if human is already a companion on someone else's application
    from app.api.attendee.crud import attendees_crud

    companion = attendees_crud.find_companion_for_popup(
        db, human_id=current_human.id, popup_id=app_in.popup_id
    )
    if companion:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You are already participating as a companion in this popup",
        )

    # Validate the scholarship request against the flow being applied to
    if app_in.scholarship_request is True:
        if not config_for(
            db,
            sales_flow_id=app_in.sales_flow_id,
            popup_id=app_in.popup_id,
        ).allows_scholarship:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This popup does not accept scholarship requests",
            )

    # Create application
    application = crud.applications_crud.create_internal(
        db,
        app_data=app_in,
        tenant_id=current_human.tenant_id,
        human_id=current_human.id,
    )

    # Send appropriate email based on application status
    await send_application_status_email(application, current_human, db)

    return _build_application_portal_public(application)


@router.patch(
    "/my/{popup_id}",
    response_model=ApplicationPortalPublic,
    summary="Update your application for a sales flow",
    dependencies=[needs("portal:applications:write")],
)
async def update_my_application(
    popup_id: uuid.UUID,
    sales_flow_id: uuid.UUID,
    app_in: ApplicationUpdate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ApplicationPortalPublic:
    """Update the current human's application in a selected sales flow."""
    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable
    from app.api.sales_flow.resolver import config_for  # noqa: PLC0415

    ensure_popup_writable(popups_crud.get(db, popup_id))

    application = crud.applications_crud.get_by_human_flow(
        db, human_id=current_human.id, sales_flow_id=sales_flow_id
    )

    if not application or application.popup_id != popup_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    # Only allow updates for draft, pending_fee, in_review, or accepted
    if application.status not in [
        ApplicationStatus.DRAFT.value,
        ApplicationStatus.PENDING_FEE.value,
        ApplicationStatus.IN_REVIEW.value,
        ApplicationStatus.ACCEPTED.value,
    ]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot update application in current status",
        )

    # Separate profile fields from application fields
    from app.api.human.crud import humans_crud
    from app.api.human.schemas import HumanUpdate

    update_data = app_in.model_dump(exclude_unset=True)

    profile_fields = {
        "first_name",
        "last_name",
        "telegram",
        "gender",
        "age",
        "residence",
    }
    profile_update = {k: v for k, v in update_data.items() if k in profile_fields}
    app_update = {k: v for k, v in update_data.items() if k not in profile_fields}

    # Enforce form validation before any state is applied: submits (and edits
    # of already-submitted applications) validate the merged state with full
    # required checks; draft saves only type-check provided values.
    resolved_custom_fields = crud.applications_crud.validate_portal_update(
        db, application, update_data
    )

    # Store exactly what was validated: incoming custom_fields replace the
    # stored answers for every field the current form renders (the portal
    # sends the full form state, so an absent key means "cleared"), while
    # answers the form no longer renders are preserved.
    if "custom_fields" in app_update:
        if app_update["custom_fields"] is None:
            del app_update["custom_fields"]
        elif resolved_custom_fields is not None:
            app_update["custom_fields"] = resolved_custom_fields

    # Update human profile if needed
    if profile_update:
        humans_crud.update(db, application.human, HumanUpdate(**profile_update))

    # Detect group-flow update (existing applicant clicking an invite link).
    # Validation mirrors create_internal so an arbitrary group_id can't be
    # injected to suppress acceptance emails or bypass whitelisting.
    is_group_join = app_update.get("group_id") is not None
    if is_group_join:
        from app.api.group.crud import groups_crud

        group = groups_crud.get(db, app_update["group_id"])
        if not group:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Group not found",
            )
        if group.popup_id != popup_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Group does not belong to this popup",
            )
        if not group.is_open and not group.has_whitelisted_email(current_human.email):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your email is not whitelisted for this group",
            )

    # Handle status change to IN_REVIEW
    if "status" in app_update:
        if hasattr(app_update["status"], "value"):
            app_update["status"] = app_update["status"].value

        # When application is pending fee payment, silently block status change to in_review
        if (
            application.status == ApplicationStatus.PENDING_FEE.value
            and app_update["status"] == ApplicationStatus.IN_REVIEW.value
        ):
            app_update["status"] = ApplicationStatus.PENDING_FEE.value

        if app_update["status"] == ApplicationStatus.IN_REVIEW.value:
            if not application.submitted_at:
                app_update["submitted_at"] = datetime.now(UTC)

    if "scholarship_request" in app_update:
        app_update["scholarship_status"] = (
            ScholarshipStatus.PENDING.value
            if app_update["scholarship_request"]
            else None
        )

    for field, value in app_update.items():
        setattr(application, field, value)

    # Capture status before approval strategy may change it
    status_before_str = application.status

    if is_group_join:
        # Group links bypass the popup strategy, but only groups that explicitly
        # enable auto-approval may accept an existing application.
        from sqlmodel import select

        from app.api.group.models import GroupMembers

        if group.auto_approve_applications:
            if current_human.red_flag:
                application.status = ApplicationStatus.REJECTED.value
                crud.applications_crud.create_snapshot(db, application, "auto_rejected")
            else:
                application.status = ApplicationStatus.ACCEPTED.value
                application.accepted_at = datetime.now(UTC)
                crud.applications_crud.create_snapshot(db, application, "auto_accepted")
                from app.api.application.crud import _maybe_grant_fee_credit

                _maybe_grant_fee_credit(db, application)
        elif application.status == ApplicationStatus.IN_REVIEW.value:
            crud.applications_crud.create_snapshot(db, application, "submitted")

        if not current_human.red_flag:
            # Sync GroupMembers junction (vigente membership). Application.group_id
            # was set via setattr above; the junction is the authoritative source
            # for "currently in this group" — see commit 756f55a.
            existing_member = db.exec(
                select(GroupMembers).where(
                    GroupMembers.group_id == app_update["group_id"],
                    GroupMembers.human_id == current_human.id,
                )
            ).first()
            if not existing_member:
                db.add(
                    GroupMembers(
                        tenant_id=current_human.tenant_id,
                        group_id=app_update["group_id"],
                        human_id=current_human.id,
                    )
                )
    elif (
        app_update.get("status") == ApplicationStatus.IN_REVIEW.value
        and application.human
    ):
        # Apply approval strategy when transitioning draft → IN_REVIEW
        # Intercept: if the flow applied through charges a fee AND it is not
        # already paid.
        if config_for(
            db,
            sales_flow_id=application.sales_flow_id,
            popup_id=application.popup_id,
        ).requires_application_fee:
            from app.api.payment.crud import payments_crud
            from app.api.payment.schemas import PaymentStatus as PmtStatus

            existing_fee = payments_crud.get_latest_fee_payment(db, application.id)
            fee_already_paid = (
                existing_fee is not None
                and existing_fee.status == PmtStatus.APPROVED.value
            )

            if fee_already_paid:
                crud.applications_crud._apply_approval_strategy(
                    db, application, application.human
                )
            else:
                application.status = ApplicationStatus.PENDING_FEE.value
                crud.applications_crud.create_snapshot(db, application, "pending_fee")
        else:
            crud.applications_crud._apply_approval_strategy(
                db, application, application.human
            )

    db.add(application)
    db.commit()
    db.refresh(application)

    # Send appropriate email based on final application status
    await send_application_status_email(
        application, current_human, db, status_before=status_before_str
    )

    return _build_application_portal_public(application)


def _resolve_directory_custom_field(
    custom: dict[str, object], *keys: str
) -> str | None:
    """Return the first nonblank text value, preserving its original content."""
    for key in keys:
        value = custom.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _build_directory_entry(attendee) -> AttendeesDirectoryEntry:
    """Build a single directory entry from a ticket-holding attendee.

    The entry is sourced from the attendee's OWN human record, so companions
    (spouse/kid/...) appear as their own people. Unlinked attendees retain the
    identity snapshot stored with their ticket. Field masking and the
    role/organization form fields only apply to the main applicant, since
    companions never filled an application form and have no privacy prefs.
    """
    human = attendee.human
    application = attendee.application
    # Match SQL category normalization while preserving the response's raw key.
    is_main = (attendee.category or "").strip().lower() == "main"

    directory_settings = next(
        (
            setting
            for setting in (human.directory_settings if human else [])
            if setting.popup_id == attendee.popup_id
        ),
        None,
    )
    shared_fields = (
        set(directory_settings.shared_fields) if directory_settings else set()
    )
    from app.api.application.directory import directory_fields_for_popup

    directory_fields = directory_fields_for_popup(getattr(attendee, "popup", None))
    enabled_fields = {
        field["id"]
        for field in directory_fields
        if isinstance(field, dict)
        and isinstance(field.get("id"), str)
        and field.get("shareable", True)
    }

    def resolve_field(field: dict) -> str | None:
        source = field.get("source")
        key = field.get("key")
        if not isinstance(key, str):
            return None
        if (
            source == "human"
            and human
            and key
            in {
                "first_name",
                "last_name",
                "email",
                "telegram",
                "residence",
                "age",
                "gender",
            }
        ):
            value = getattr(human, key, None)
        elif source == "application" and application and is_main:
            aliases = {
                "role": ("role", "role_in_the_organization"),
                "organization": ("organization", "organization_you_represent"),
            }.get(key, (key,))
            custom_fields = application.custom_fields or {}
            value = next(
                (
                    custom_fields.get(alias)
                    for alias in aliases
                    if custom_fields.get(alias)
                ),
                None,
            )
        elif source == "attendee":
            value = (attendee.additional_data or {}).get(key)
        else:
            value = None
        return value if isinstance(value, str) and value.strip() else None

    dynamic_fields = [
        {
            "id": field["id"],
            "label": field.get("label", field["id"]),
            "value": (resolve_field(field) if field["id"] in shared_fields else "*"),
        }
        for field in directory_fields
        if isinstance(field, dict)
        and isinstance(field.get("id"), str)
        and field.get("shareable", True)
    ]

    field_aliases = {
        "role": {"role", "role_in_the_organization"},
        "organization": {"organization", "organization_you_represent"},
    }

    def matching_configured_ids(field: str) -> set[str]:
        aliases = field_aliases.get(field, {field})
        return {
            configured["id"]
            for configured in directory_fields
            if isinstance(configured, dict)
            and configured.get("source")
            in {
                "human"
                if field
                in {
                    "first_name",
                    "last_name",
                    "email",
                    "telegram",
                    "residence",
                    "age",
                    "gender",
                }
                else "application"
            }
            and configured.get("key") in aliases
            and isinstance(configured.get("id"), str)
            and configured.get("shareable", True)
        }

    def is_enabled(field: str) -> bool:
        return field in enabled_fields or bool(matching_configured_ids(field))

    def is_shared(field: str) -> bool:
        return field in shared_fields or bool(
            matching_configured_ids(field) & shared_fields
        )

    def mask(field: str, value: str | None) -> str | None:
        if not is_enabled(field):
            return None
        return value if is_shared(field) else "*"

    # Each AttendeeProducts row is one ticket — dedupe by product_id so the
    # directory shows each product once even if the attendee holds several
    # tickets of it.
    products: list[DirectoryProduct] = []
    seen_pids: set[uuid.UUID] = set()
    for ap in attendee.attendee_products:
        if (
            ap.attendee_id is None
            or ap.revoked_at is not None
            or ap.product_category_snapshot != "ticket"
        ):
            continue
        if ap.product_id in seen_pids:
            continue
        seen_pids.add(ap.product_id)
        p = ap.product
        products.append(
            DirectoryProduct(
                id=p.id,
                name=p.name,
                slug=p.slug,
                category=p.category,
                duration_type=p.duration_type,
            )
        )

    # role/organization come from the application form — only meaningful for the
    # main applicant. Companions get blank values. Prefer canonical keys, then
    # known form aliases; mask the resolved values under the canonical keys.
    custom = (application.custom_fields or {}) if (is_main and application) else {}

    return AttendeesDirectoryEntry(
        id=attendee.id,
        first_name=mask("first_name", human.first_name if human else attendee.name),
        last_name=mask("last_name", human.last_name if human else None),
        email=mask("email", human.email if human else attendee.email),
        telegram=mask("telegram", human.telegram if human else None),
        role=mask(
            "role",
            _resolve_directory_custom_field(custom, "role", "role_in_the_organization"),
        ),
        organization=mask(
            "organization",
            _resolve_directory_custom_field(
                custom, "organization", "organization_you_represent"
            ),
        ),
        residence=mask("residence", human.residence if human else None),
        age=mask("age", human.age if human else None),
        gender=mask("gender", human.gender if human else None),
        picture_url=human.picture_url if human else None,
        participation=products,
        category=attendee.category,
        fields=dynamic_fields,
        associated_attendees=[],
    )


def _ensure_attendee_directory_enabled(
    db: HumanTenantSession, popup_id: uuid.UUID
) -> None:
    from sqlmodel import select as _select

    from app.api.popup.crud import popups_crud
    from app.api.sales_flow.models import SalesFlows
    from app.api.sales_flow.schemas import SalesFlowType

    popup = popups_crud.get(db, popup_id)
    # A directory exists where people applied. Asked of the popup, a gathering
    # that takes applications through one door and sells through another had
    # no directory at all — or had one for buyers who never applied.
    takes_applications = (
        db.exec(
            _select(SalesFlows.id)
            .where(
                SalesFlows.popup_id == popup_id,
                SalesFlows.type == SalesFlowType.application.value,
            )
            .limit(1)
        ).first()
        is not None
    )
    if not popup or not takes_applications or not popup.show_attendee_directory:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attendee directory not found",
        )


@router.get(
    "/my/directory/{popup_id}",
    response_model=ListModel[AttendeesDirectoryEntry],
    summary="List the attendees directory for a popup",
    dependencies=[needs("portal:directory:read")],
)
def list_attendees_directory(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
    q: str | None = None,
    hide_empty_rows: bool = False,
) -> ListModel[AttendeesDirectoryEntry]:
    """List attendees directory for a popup (Portal).

    Returns ticket-holding attendees in the popup's primary sales flow (or
    without an application). A ticket grants directory eligibility regardless
    of application status. Respects each human's popup-scoped sharing settings.
    When hide_empty_rows is true, excludes entries without shared, nonblank
    name, email, Telegram, role or organization. Residence, age and gender remain
    in the response but do not determine portal row visibility. The default
    listing and CSV export do not apply the empty-row filter.
    """
    # Access checks run on every request; only the caller-independent page
    # below is cached.
    ensure_api_key_popup(token_payload, popup_id)
    _ensure_attendee_directory_enabled(db, popup_id)
    ensure_directory_viewer(db, popup_id, current_human)

    def compute() -> ListModel[AttendeesDirectoryEntry]:
        attendees, total = crud.applications_crud.find_directory(
            db,
            popup_id=popup_id,
            skip=skip,
            limit=limit,
            q=q,
            hide_empty_rows=hide_empty_rows,
        )
        return ListModel[AttendeesDirectoryEntry](
            results=[_build_directory_entry(a) for a in attendees],
            paging=Paging(offset=skip, limit=limit, total=total),
        )

    return directory_cache.get_or_compute(
        tenant_id=current_human.tenant_id,
        popup_id=popup_id,
        params=(skip, limit, q or None, hide_empty_rows),
        ttl_seconds=settings.DIRECTORY_CACHE_TTL_SECONDS,
        compute=compute,
    )


@router.put(
    "/my/directory/{popup_id}/profile-data",
    response_model=dict[str, str],
    summary="Update your popup-specific directory data",
    dependencies=[needs("portal:profile:write")],
)
def update_my_directory_values(
    popup_id: uuid.UUID,
    body: DirectoryValuesUpdate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> dict[str, str]:
    try:
        values = crud.applications_crud.update_directory_values(
            db, popup_id, current_human.id, body.values
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    directory_cache.invalidate_popup(popup_id)
    return values


@router.get(
    "/my/directory/{popup_id}/profile-data",
    response_model=dict[str, str],
    summary="Get your popup-specific directory data",
    dependencies=[needs("portal:profile:read")],
)
def get_my_directory_values(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> dict[str, str]:
    try:
        return crud.applications_crud.get_directory_values(
            db, popup_id, current_human.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/my/directory/{popup_id}/csv",
    summary="Export the attendees directory for a popup as CSV",
    dependencies=[needs("portal:directory:read")],
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "description": "Attendees directory CSV",
            "content": {"text/csv": {"schema": {"type": "string"}}},
        }
    },
)
def export_attendees_directory_csv(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    q: str | None = None,
) -> Response:
    """Export attendees directory as CSV (Portal).

    No pagination — fetches all matching primary-flow entries.
    """
    ensure_api_key_popup(token_payload, popup_id)
    _ensure_attendee_directory_enabled(db, popup_id)
    ensure_directory_viewer(db, popup_id, current_human)

    attendees, _ = crud.applications_crud.find_directory(
        db,
        popup_id=popup_id,
        skip=0,
        limit=10000,
        q=q,
    )

    entries = [_build_directory_entry(a) for a in attendees]

    output = io.StringIO()
    writer = csv.writer(output)
    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db, popup_id)
    from app.api.application.directory import directory_fields_for_popup

    configured_fields = [
        field
        for field in (directory_fields_for_popup(popup) if popup else [])
        if isinstance(field, dict)
        and isinstance(field.get("id"), str)
        and field.get("shareable", True)
        and field["id"]
        not in {
            "first_name",
            "last_name",
            "email",
            "telegram",
            "role",
            "organization",
            "residence",
            "age",
            "gender",
        }
    ]
    writer.writerow(
        [
            "First Name",
            "Last Name",
            "Email",
            "Telegram",
            "Role",
            "Organization",
            "Residence",
            "Age",
            "Gender",
            *(field.get("label", field["id"]) for field in configured_fields),
        ]
    )
    for e in entries:
        values = {field["id"]: field["value"] for field in e.fields}
        writer.writerow(
            [
                e.first_name or "",
                e.last_name or "",
                e.email or "",
                e.telegram or "",
                e.role or "",
                e.organization or "",
                e.residence or "",
                e.age or "",
                e.gender or "",
                *(values.get(field["id"]) or "" for field in configured_fields),
            ]
        )

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=attendees.csv"},
    )


@router.post(
    "/my/{popup_id}/attendees",
    response_model=ApplicationPortalPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Add an attendee to your application",
    dependencies=[needs("portal:attendees:write")],
)
async def add_my_attendee(
    popup_id: uuid.UUID,
    attendee_in: AttendeeCreate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ApplicationPortalPublic:
    """Add an attendee to current human's application (Portal)."""
    application = crud.applications_crud.get_by_human_popup(
        db, human_id=current_human.id, popup_id=popup_id
    )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable

    ensure_popup_writable(popups_crud.get(db, popup_id))

    if attendee_in.category_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An attendee category is required",
        )
    from app.api.attendee_category.crud import attendee_categories_crud

    if (
        application.sales_flow_id is None
        or attendee_in.category_id
        not in attendee_categories_crud.allowed_ids_for_flow(
            db, application.sales_flow_id
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This attendee category is not enabled for the sales flow",
        )

    crud.applications_crud.create_attendee(
        db,
        application=application,
        name=attendee_in.name,
        category_id=attendee_in.category_id,
        email=attendee_in.email,
        gender=attendee_in.gender,
    )

    return _build_application_portal_public(application)


@router.patch(
    "/my/{popup_id}/attendees/{attendee_id}",
    response_model=ApplicationPortalPublic,
    summary="Update an attendee on your application",
    dependencies=[needs("portal:attendees:write")],
)
async def update_my_attendee(
    popup_id: uuid.UUID,
    attendee_id: uuid.UUID,
    attendee_in: AttendeeUpdate,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ApplicationPortalPublic:
    """Update an attendee in current human's application (Portal)."""
    from app.api.attendee.crud import attendees_crud

    application = crud.applications_crud.get_by_human_popup(
        db, human_id=current_human.id, popup_id=popup_id
    )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    # Find attendee
    attendee = next((a for a in application.attendees if a.id == attendee_id), None)
    if not attendee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attendee not found",
        )

    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable

    ensure_popup_writable(popups_crud.get(db, popup_id))

    # Check for duplicate email
    if attendee_in.email:
        existing_emails = [
            a.email for a in application.attendees if a.email and a.id != attendee_id
        ]
        if attendee_in.email.lower() in existing_emails:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attendee with this email already exists",
            )

    attendees_crud.update_attendee(db, attendee, attendee_in)
    db.refresh(application)

    return _build_application_portal_public(application)


@router.delete(
    "/my/{popup_id}/attendees/{attendee_id}",
    response_model=ApplicationPortalPublic,
    summary="Remove an attendee from your application",
    dependencies=[needs("portal:attendees:write")],
)
async def delete_my_attendee(
    popup_id: uuid.UUID,
    attendee_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> ApplicationPortalPublic:
    """Delete an attendee from current human's application (Portal)."""
    application = crud.applications_crud.get_by_human_popup(
        db, human_id=current_human.id, popup_id=popup_id
    )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )

    from app.api.popup.crud import popups_crud
    from app.api.popup.guards import ensure_popup_writable

    ensure_popup_writable(popups_crud.get(db, popup_id))

    crud.applications_crud.delete_attendee(db, application, attendee_id)

    return _build_application_portal_public(application)


@router.patch(
    "/{application_id}/scholarship",
    response_model=ApplicationPublic,
)
async def review_scholarship(
    application_id: uuid.UUID,
    decision: ScholarshipDecisionRequest,
    db: AdminOrApiKeySession_ApplicationsWrite,
    _: AdminOrApiKey_ApplicationsWrite,
) -> ApplicationPublic:
    """Approve or reject a scholarship request on an application (BO admin only).

    Updates scholarship fields and re-runs the approval calculator.
    If the application transitions to ACCEPTED as a result, sends the
    appropriate scholarship acceptance email to the applicant.
    """
    # Capture status before the CRUD call so we can detect transitions
    application = crud.applications_crud.get(db, application_id)
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )
    status_before = application.status

    # Perform scholarship decision + recalculate approval status
    application = crud.applications_crud.review_scholarship(
        db,
        application_id=application_id,
        decision=decision,
    )

    # Send email only if status changed (e.g., IN_REVIEW → ACCEPTED)
    if application.human:
        await send_application_status_email(
            application,
            application.human,
            db,
            status_before=status_before,
        )

    return _build_application_public(application)


# ---------------------------------------------------------------------------
# Comments — a shared review thread on an application. Any operator reads and
# adds; the author edits their own; the author or a superadmin soft-deletes.
# Scoped to the caller's tenant (superadmin bypass). Mirrors human comments.
# ---------------------------------------------------------------------------
def _get_application_in_tenant_or_404(db, application_id: uuid.UUID, current_user):  # noqa: ANN001
    """Load an application or 404, hiding applications outside the caller's tenant."""
    application = crud.applications_crud.get(db, application_id)
    if not application or (
        current_user.role != UserRole.SUPERADMIN
        and application.tenant_id != current_user.tenant_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found",
        )
    return application


@router.get(
    "/{application_id}/comments",
    response_model=ListModel[ApplicationCommentPublic],
)
async def list_application_comments(
    application_id: uuid.UUID,
    db: UserOrApiKeySession_ApplicationsRead,
    current_user: UserOrApiKey_ApplicationsRead,
) -> ListModel[ApplicationCommentPublic]:
    """List an application's comments, oldest first."""
    _get_application_in_tenant_or_404(db, application_id, current_user)
    comments = crud.applications_crud.list_comments(db, application_id)
    return ListModel[ApplicationCommentPublic](
        results=[ApplicationCommentPublic.model_validate(c) for c in comments],
        paging=Paging(offset=0, limit=len(comments), total=len(comments)),
    )


@router.post(
    "/{application_id}/comments",
    response_model=ApplicationCommentPublic,
    status_code=status.HTTP_201_CREATED,
)
async def create_application_comment(
    application_id: uuid.UUID,
    comment_in: ApplicationCommentCreate,
    db: TenantSession,
    current_user: CurrentOperator,
) -> ApplicationCommentPublic:
    """Add a comment to an application."""
    application = _get_application_in_tenant_or_404(db, application_id, current_user)
    comment = crud.applications_crud.create_comment(
        db,
        application,
        comment_in,
        author_user_id=current_user.id,
        author_name=current_user.full_name,
        author_email=current_user.email,
    )
    return ApplicationCommentPublic.model_validate(comment)


@router.put(
    "/{application_id}/comments/{comment_id}",
    response_model=ApplicationCommentPublic,
)
async def update_application_comment(
    application_id: uuid.UUID,
    comment_id: uuid.UUID,
    comment_in: ApplicationCommentUpdate,
    db: TenantSession,
    current_user: CurrentOperator,
) -> ApplicationCommentPublic:
    """Edit your own comment."""
    _get_application_in_tenant_or_404(db, application_id, current_user)
    comment = db.get(ApplicationComment, comment_id)
    if (
        not comment
        or comment.application_id != application_id
        or comment.deleted_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found"
        )
    if comment.author_user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only edit your own comments",
        )
    comment = crud.applications_crud.update_comment(db, comment, comment_in)
    return ApplicationCommentPublic.model_validate(comment)


@router.delete(
    "/{application_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_application_comment(
    application_id: uuid.UUID,
    comment_id: uuid.UUID,
    db: TenantSession,
    current_user: CurrentOperator,
) -> None:
    """Soft-delete a comment: the author, or any superadmin. Row is preserved."""
    _get_application_in_tenant_or_404(db, application_id, current_user)
    comment = db.get(ApplicationComment, comment_id)
    if (
        not comment
        or comment.application_id != application_id
        or comment.deleted_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found"
        )
    if (
        current_user.role != UserRole.SUPERADMIN
        and comment.author_user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own comments",
        )
    crud.applications_crud.soft_delete_comment(db, comment)


# ---------------------------------------------------------------------------
# Portal access endpoint (CAP-A)
# ---------------------------------------------------------------------------


@portal_router.get(
    "/popup/{popup_id}/access",
    response_model=PopupAccessResponse,
    summary="Resolve your access for a popup",
    dependencies=[needs("portal:applications:write")],
)
async def get_popup_access(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
) -> PopupAccessResponse:
    """Resolve access for the authenticated Human to a specific popup.

    Runs the 7-step access ladder and returns a structured tristate response:
    - allowed: bool
    - source: which ladder step granted access (application/attendee/payment/companion)
    - application_status: the application's status when an application exists
    - reason: denial reason (no_access/application_pending/application_rejected)

    Requires OTP-authenticated Human token. Always returns 200 (never 404).
    """
    return crud.applications_crud.resolve_popup_access(db, current_human.id, popup_id)
