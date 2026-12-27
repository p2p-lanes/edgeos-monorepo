import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from loguru import logger

from app.api.event_participant import attendance, crud
from app.api.event_participant.check_in import (
    ensure_attendance_mode,
    ensure_check_in_window_open,
    human_display_name,
    is_scheduled_occurrence,
    lock_event_for_capacity,
    perform_check_in,
    reject,
    resolve_occurrence_window,
    user_display_name,
)
from app.api.event_participant.schemas import (
    AttendanceEntry,
    AttendanceLookupResult,
    AttendanceRoster,
    AttendeeEmailsResponse,
    CheckInMethod,
    EventCheckInEvent,
    EventCheckInResult,
    EventParticipantCreate,
    EventParticipantPublic,
    EventParticipantUpdate,
    ManualCheckInRequest,
    ManualCheckInResult,
    ParticipantStatus,
    RegisterRequest,
    RsvpEligibility,
    VoidCheckInRequest,
)
from app.api.popup.guards import (
    CallerToken,
    ensure_api_key_popup,
    ensure_popup_events_writable,
    ensure_popup_takes_attendance,
    get_published_popup_or_404,
)
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.core.concurrency import run_async
from app.core.dependencies.users import (
    AdminOrApiKey_EventsRead,
    AdminOrApiKey_RsvpWrite,
    AdminOrApiKeySession_EventsRead,
    AdminOrApiKeySession_RsvpWrite,
    CurrentHuman,
    HumanTenantSession,
    needs,
)

router = APIRouter(prefix="/event-participants", tags=["event-participants"])


def _participants_with_names(db, participants: list) -> list[EventParticipantPublic]:
    """Serialize participants, joining Humans to fill in first/last names.

    Runs a single ``profile_id IN (...)`` query so the list endpoints remain
    O(1) in DB round-trips regardless of how many participants an event has.
    """
    from sqlmodel import select

    from app.api.event.models import Events
    from app.api.human.models import Humans

    if not participants:
        return []
    profile_ids = {p.profile_id for p in participants}
    event_ids = {p.event_id for p in participants}
    rows = db.exec(select(Humans).where(Humans.id.in_(profile_ids))).all()
    events = db.exec(select(Events).where(Events.id.in_(event_ids))).all()
    names = {h.id: (h.first_name, h.last_name) for h in rows}
    popup_ids = {event.id: event.popup_id for event in events}
    out: list[EventParticipantPublic] = []
    for p in participants:
        public = EventParticipantPublic.model_validate(p)
        public.popup_id = popup_ids.get(p.event_id)
        first, last = names.get(p.profile_id, (None, None))
        public.first_name = first
        public.last_name = last
        out.append(public)
    return out


# ---------------------------------------------------------------------------
# Backoffice endpoints (user token)
# ---------------------------------------------------------------------------


@router.get("", response_model=ListModel[EventParticipantPublic])
def list_participants(
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    token_payload: CallerToken,
    event_id: uuid.UUID | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
    occurrence_start: datetime | None = None,
    scope_to_occurrence: bool = False,
) -> ListModel[EventParticipantPublic]:
    """Read participants for the backoffice, optionally scoped to one date.

    A timestamp selects that occurrence. scope_to_occurrence without a
    timestamp selects NULL registrations (one-offs and detached children).
    Requests without either option retain the existing series-wide listing.
    """
    scoped = scope_to_occurrence or occurrence_start is not None
    host_id = None
    if scoped:
        if event_id is None:
            raise HTTPException(400, "event_id is required for occurrence filtering")
        if occurrence_start is not None:
            if occurrence_start.tzinfo is None:
                raise HTTPException(400, "occurrence_start must include a timezone")
            occurrence_start = occurrence_start.astimezone(UTC)
        from app.api.event.crud import events_crud

        event = events_crud.get(db, event_id)
        if not event:
            raise HTTPException(404, "Event not found")
        ensure_api_key_popup(token_payload, event.popup_id)
        host_id = event.host_id
    if event_id:
        participants, total = crud.event_participants_crud.find_by_event(
            db,
            event_id=event_id,
            skip=skip,
            limit=limit,
            occurrence_start=occurrence_start,
            scope_to_occurrence=scoped,
            exclude_profile_id=host_id,
        )
    else:
        participants, total = crud.event_participants_crud.find(
            db, skip=skip, limit=limit
        )

    return ListModel[EventParticipantPublic](
        results=_participants_with_names(db, participants),
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/{participant_id}", response_model=EventParticipantPublic)
def get_participant(
    participant_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
) -> EventParticipantPublic:
    """Get one event participant with its resolved gathering."""
    participant = crud.event_participants_crud.get(db, participant_id)
    if not participant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Participant not found",
        )
    return _participants_with_names(db, [participant])[0]


@router.post(
    "", response_model=EventParticipantPublic, status_code=status.HTTP_201_CREATED
)
def admin_add_participant(
    participant_in: EventParticipantCreate,
    db: AdminOrApiKeySession_RsvpWrite,
    current_user: AdminOrApiKey_RsvpWrite,
) -> EventParticipantPublic:
    """Admin adds a participant to an event (backoffice)."""
    from app.api.event.crud import events_crud
    from app.api.event_participant.models import EventParticipants
    from app.api.shared.enums import UserRole

    event = events_crud.get(db, participant_in.event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if participant_in.profile_id == event.host_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The event host cannot be added as a participant",
        )

    existing = crud.event_participants_crud.get_by_event_and_profile(
        db, participant_in.event_id, participant_in.profile_id
    )
    if existing and existing.status != ParticipantStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Already registered"
        )
    if existing:
        existing.status = ParticipantStatus.REGISTERED
        existing.role = participant_in.role
        existing.message = participant_in.message
        db.add(existing)
        db.commit()
        db.refresh(existing)
        return EventParticipantPublic.model_validate(existing)

    tenant_id = (
        event.tenant_id
        if current_user.role == UserRole.SUPERADMIN
        else current_user.tenant_id
    )
    p_data = participant_in.model_dump()
    p_data["tenant_id"] = tenant_id
    participant = EventParticipants(**p_data)
    db.add(participant)
    db.commit()
    db.refresh(participant)
    return EventParticipantPublic.model_validate(participant)


@router.patch("/{participant_id}", response_model=EventParticipantPublic)
def update_participant(
    participant_id: uuid.UUID,
    participant_in: EventParticipantUpdate,
    db: AdminOrApiKeySession_RsvpWrite,
    _: AdminOrApiKey_RsvpWrite,
) -> EventParticipantPublic:
    """Update a participant (backoffice)."""

    participant = crud.event_participants_crud.get(db, participant_id)
    if not participant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found"
        )

    updated = crud.event_participants_crud.update(db, participant, participant_in)

    return EventParticipantPublic.model_validate(updated)


@router.delete("/{participant_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_participant(
    participant_id: uuid.UUID,
    db: AdminOrApiKeySession_RsvpWrite,
    _: AdminOrApiKey_RsvpWrite,
) -> None:
    """Delete a participant (backoffice)."""

    participant = crud.event_participants_crud.get(db, participant_id)
    if not participant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found"
        )

    crud.event_participants_crud.delete(db, participant)


# ---------------------------------------------------------------------------
# Portal endpoints (human token)
# ---------------------------------------------------------------------------


def _resolve_occurrence_start(
    event, occurrence_start: datetime | None, *, require_scheduled: bool = False
) -> datetime | None:
    """Validate the (event, occurrence_start) pair for portal RSVP endpoints.

    Recurring events require ``occurrence_start`` so each registration
    targets a single instance. One-off events ignore it (and reject it,
    to avoid fragmented data).

    ``require_scheduled`` also rejects instants the series never produces:
    made-up times, or dates removed via EXDATE. Registration sets it; cancel
    and check-in leave it off so an RSVP taken before an occurrence was
    removed can still be withdrawn.
    """
    is_recurring = bool(event.rrule)
    if is_recurring and occurrence_start is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="occurrence_start is required for recurring events",
        )
    if not is_recurring and occurrence_start is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="occurrence_start is not allowed for non-recurring events",
        )
    if (
        require_scheduled
        and occurrence_start is not None
        and not is_scheduled_occurrence(event, occurrence_start)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="occurrence_start does not match a scheduled occurrence",
        )
    return occurrence_start


@router.get("/portal/eligibility/{popup_id}", response_model=RsvpEligibility)
def get_portal_rsvp_eligibility(
    popup_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> RsvpEligibility:
    ensure_api_key_popup(token_payload, popup_id)
    return crud.event_participants_crud.eligibility_by_human(
        db, popup_id, {current_human.id}
    )[current_human.id]


@router.get("/portal/participants", response_model=ListModel[EventParticipantPublic])
def list_portal_participants(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    event_id: uuid.UUID,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
    occurrence_start: datetime | None = None,
) -> ListModel[EventParticipantPublic]:
    """List participants for an event (portal).

    When ``occurrence_start`` is provided, scope the result to that single
    occurrence; otherwise return every participant row of the event (used
    by the admin/owner participants section that wants the full picture).
    """
    from app.api.application.crud import applications_crud
    from app.api.event.crud import events_crud

    # Popup-scoped API keys may only list participants of their own popup's
    # events. Resolved up-front so an unknown event fails closed for keys.
    event = events_crud.get(db, event_id)
    ensure_api_key_popup(token_payload, event.popup_id if event else None)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    from app.services.event_visibility import ensure_event_visible_to_human

    ensure_event_visible_to_human(db, event, current_human)

    participants, total = crud.event_participants_crud.find_by_event(
        db,
        event_id=event_id,
        skip=skip,
        limit=limit,
        occurrence_start=occurrence_start,
        scope_to_occurrence=occurrence_start is not None,
        exclude_profile_id=event.host_id,
    )

    # Privacy: drop participants who did not share their name in popup-scoped
    # directory settings. Excluding (not masking) keeps the RSVP list from
    # leaking a name the attendee chose to hide.
    if event is not None and participants:
        hidden = applications_crud.human_ids_hiding_name(
            db,
            event.popup_id,
            [p.profile_id for p in participants],
        )
        if hidden:
            dropped = sum(1 for p in participants if p.profile_id in hidden)
            participants = [p for p in participants if p.profile_id not in hidden]
            total = max(total - dropped, len(participants))

    return ListModel[EventParticipantPublic](
        results=_participants_with_names(db, participants),
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/portal/attendee-emails", response_model=AttendeeEmailsResponse)
def list_portal_attendee_emails(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    event_id: uuid.UUID,
    occurrence_start: datetime | None = None,
) -> AttendeeEmailsResponse:
    """Emails of an event's active RSVPers, for its managers (portal).

    Gated to the event's owner/host/collaborators so they can contact
    everyone who RSVPed. Unlike the participants list, this includes every
    active (non-cancelled) registrant regardless of the directory name-hide
    flag — this is the organiser reaching their own attendees, not a public
    listing. Emails are deduplicated and kept in registration order.
    """
    from sqlmodel import select

    from app.api.event.crud import events_crud
    from app.api.event.router import _human_id_manages_event
    from app.api.human.models import Humans

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    if not _human_id_manages_event(event, current_human.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the event's host or collaborators can view attendees",
        )
    # Ended popups keep this open for follow-ups; unpublished ones do not.
    get_published_popup_or_404(db, event.popup_id)

    participants, _ = crud.event_participants_crud.find_by_event(
        db,
        event_id=event_id,
        skip=0,
        limit=10000,
        occurrence_start=occurrence_start,
        scope_to_occurrence=occurrence_start is not None,
    )
    active = [
        p
        for p in participants
        if p.status != ParticipantStatus.CANCELLED and p.profile_id != event.host_id
    ]
    if not active:
        return AttendeeEmailsResponse(emails=[], count=0)

    profile_ids = {p.profile_id for p in active}
    rows = db.exec(select(Humans).where(Humans.id.in_(profile_ids))).all()
    email_by_id = {h.id: h.email for h in rows if h.email}

    seen: set[str] = set()
    emails: list[str] = []
    for p in active:
        email = email_by_id.get(p.profile_id)
        if email and email not in seen:
            seen.add(email)
            emails.append(email)
    return AttendeeEmailsResponse(emails=emails, count=len(emails))


@router.post(
    "/portal/register/{event_id}",
    response_model=EventParticipantPublic,
    summary="RSVP to an event",
    # JWT path: only the portal:* wildcard (regular portal users) passes.
    # Third-party JWTs must use the api-key surface with `rsvp:write`.
    # API-key callers bypass this guard (see require_human_scope) and are
    # gated by _PAT_ROUTE_POLICIES in core.security.
    dependencies=[needs("portal:*")],
)
def register_for_event(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    body: RegisterRequest | None = None,
) -> EventParticipantPublic:
    """Register current human for an event (portal)."""
    from app.api.event.crud import events_crud
    from app.api.event.schemas import EventStatus
    from app.api.event_participant.models import EventParticipants
    from app.api.popup.crud import popups_crud

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    if event.status != EventStatus.PUBLISHED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Event is not published"
        )
    from app.services.event_visibility import ensure_event_visible_to_human

    ensure_event_visible_to_human(db, event, current_human)
    if event.host_id == current_human.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The event host cannot RSVP as a participant",
        )

    access = crud.event_participants_crud.eligibility_by_human(
        db, event.popup_id, {current_human.id}
    )[current_human.id]
    if not access.allowed:
        detail = (
            "Your application was not accepted, so you can't RSVP to events."
            if access.reason == "rejected"
            else "You need a purchased ticket for this popup to RSVP."
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )

    occ_start = _resolve_occurrence_start(
        event, body.occurrence_start if body else None, require_scheduled=True
    )
    if event.venue_id is not None and occ_start is not None:
        from app.api.event.crud import closed_occurrence_starts

        if closed_occurrence_starts(
            db,
            venue_id=event.venue_id,
            starts=[occ_start],
            duration=event.end_time - event.start_time,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This occurrence falls on a venue closure.",
            )

    # Serialize the read-modify-write below against every other seat-taking
    # write for this event (another RSVP, or a QR check-in that creates the
    # participation). Without it the count-then-insert can interleave and
    # two callers both take the last seat. See lock_event_for_capacity.
    lock_event_for_capacity(db, event_id)

    existing = crud.event_participants_crud.get_by_event_and_profile(
        db, event_id, current_human.id, occurrence_start=occ_start
    )
    if existing and existing.status != ParticipantStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Already registered"
        )

    if event.max_participant:
        active_count = crud.event_participants_crud.count_active_for_event(
            db, event_id, occurrence_start=occ_start
        )
        if active_count >= event.max_participant:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="Event is full"
            )

    if existing:
        existing.status = ParticipantStatus.REGISTERED
        existing.role = body.role if body else existing.role
        existing.message = body.message if body else existing.message
        existing.registered_at = datetime.now(UTC)
        db.add(existing)
        db.commit()
        db.refresh(existing)
        run_async(
            _notify_rsvp,
            db,
            event,
            current_human,
            method="REQUEST",
            occurrence_start=occ_start,
        )
        return EventParticipantPublic.model_validate(existing)

    req = body or RegisterRequest()
    participant = EventParticipants(
        tenant_id=current_human.tenant_id,
        event_id=event_id,
        profile_id=current_human.id,
        role=req.role,
        message=req.message,
        occurrence_start=occ_start,
    )
    db.add(participant)
    db.commit()
    db.refresh(participant)
    run_async(
        _notify_rsvp,
        db,
        event,
        current_human,
        method="REQUEST",
        occurrence_start=occ_start,
    )
    return EventParticipantPublic.model_validate(participant)


async def _notify_rsvp(
    db,
    event,
    human,
    *,
    method: str,
    occurrence_start: datetime | None = None,
) -> None:
    """Send a single iTIP message to the human who just RSVPed/cancelled.

    For recurring events, ``occurrence_start`` shifts the calendar entry to
    the specific instance the user RSVPed to, so the message imports as a
    one-off appointment on that day instead of as the whole series.

    Uses the current event ``ical_sequence`` so the recipient's calendar
    client correlates this email with any existing entry from a prior
    invitation. No SEQUENCE bump — this is one-to-one delivery, not an
    organiser-driven update.
    """
    from app.services.event_itip import send_itip_to_single_recipient

    if not human.email:
        return
    try:
        await send_itip_to_single_recipient(
            db,
            event,
            email=human.email,
            first_name=human.first_name or "",
            human_id=human.id,
            method=method,
            occurrence_start=occurrence_start,
            # Always the human acting on their own registration, whether
            # registering (REQUEST) or withdrawing (CANCEL). On CANCEL this
            # selects the "registration cancelled" email instead of the
            # organiser-driven "event cancelled" notice.
            is_self_rsvp=True,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("iTIP {} delivery to {} failed: {}", method, human.email, exc)


@router.post(
    "/portal/cancel-registration/{event_id}",
    response_model=EventParticipantPublic,
    summary="Cancel your RSVP to an event",
    # JWT path: only the portal:* wildcard (regular portal users) passes.
    # Third-party JWTs must use the api-key surface with `rsvp:write`.
    # API-key callers bypass this guard (see require_human_scope) and are
    # gated by _PAT_ROUTE_POLICIES in core.security.
    dependencies=[needs("portal:*")],
)
def cancel_registration(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    body: RegisterRequest | None = None,
) -> EventParticipantPublic:
    """Cancel current human's registration (portal).

    Body is reused from RegisterRequest for the optional ``occurrence_start``
    field; ``role``/``message`` are ignored on cancel.
    """
    from app.api.event.crud import events_crud
    from app.api.popup.crud import popups_crud

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    ensure_popup_events_writable(popups_crud.get(db, event.popup_id))
    occ_start = _resolve_occurrence_start(
        event, body.occurrence_start if body else None
    )

    existing = crud.event_participants_crud.get_by_event_and_profile(
        db, event_id, current_human.id, occurrence_start=occ_start
    )
    if not existing or existing.status == ParticipantStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No active registration found"
        )
    if existing.status == ParticipantStatus.CHECKED_IN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An RSVP cannot be cancelled after check-in",
        )

    existing.status = ParticipantStatus.CANCELLED
    db.add(existing)
    db.commit()
    db.refresh(existing)

    run_async(
        _notify_rsvp,
        db,
        event,
        current_human,
        method="CANCEL",
        occurrence_start=occ_start,
    )

    return EventParticipantPublic.model_validate(existing)


@router.post(
    "/portal/check-in/{event_id}",
    response_model=EventCheckInResult,
    summary="Check in to an event by scanning the organizer's QR",
    # JWT path: only the portal:* wildcard (regular portal users) passes, so
    # a third-party JWT cannot mark attendance. API keys never reach here at
    # all — the route is absent from _PAT_ROUTE_POLICIES, which fails closed.
    dependencies=[needs("portal:*")],
)
def check_in(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    body: RegisterRequest | None = None,
) -> EventCheckInResult:
    """Register the caller's attendance at an event (portal).

    The single write behind the organizer's QR. Reached by scanning a fixed
    portal URL, so it cannot assume a prior RSVP: when there is no
    participation it creates one directly as ``checked_in``.

    Every failure carries a ``{"code", "message"}`` detail so the landing
    page can show the right sentence without matching English strings.
    """
    from app.api.event.crud import events_crud
    from app.api.event.schemas import EventStatus
    from app.api.event_settings.crud import event_settings_crud
    from app.api.popup.crud import popups_crud
    from app.services.event_visibility import ensure_event_visible_to_human

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)

    popup = popups_crud.get(db, event.popup_id)
    # Past its last day still takes check-ins; the event's window decides.
    ensure_popup_takes_attendance(popup)

    settings = event_settings_crud.get_by_popup_id(db, event.popup_id)
    if settings and not settings.event_enabled:
        raise reject(
            status.HTTP_403_FORBIDDEN,
            "events_disabled",
            "Events are disabled for this popup.",
        )

    if event.status != EventStatus.PUBLISHED:
        raise reject(
            status.HTTP_400_BAD_REQUEST,
            "event_not_published",
            "This event is not published.",
        )
    # The QR only works in self_checkin. Checked on the server because the
    # URL outlives the panel that showed it: switching the event to
    # host_rollcall or none must stop a copied link from working.
    ensure_attendance_mode(event, CheckInMethod.QR)
    if event.host_id == current_human.id:
        raise reject(
            status.HTTP_409_CONFLICT,
            "event_host_cannot_attend",
            "Event hosts cannot check in as participants.",
        )

    # 404s for a private event the caller was never invited to, so the QR
    # leaks nothing to someone who was merely forwarded the link. Who can
    # browse the calendar is a separate question: the QR is at the door.
    ensure_event_visible_to_human(db, event, current_human, check_calendar_access=False)

    # The shared resolver answers with plain developer strings ("occurrence_start
    # is required for recurring events"). Every other caller is a UI acting on
    # its own data; here the detail reaches whoever just pointed a phone at a
    # QR, so mismatches are re-raised under the code the landing page localizes.
    try:
        occ_start = _resolve_occurrence_start(
            event, body.occurrence_start if body else None
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_400_BAD_REQUEST:
            raise
        raise reject(
            status.HTTP_400_BAD_REQUEST,
            "occurrence_not_scheduled",
            "This link does not point at a scheduled date of this event.",
        ) from exc

    window_start, window_end = resolve_occurrence_window(event, occ_start)
    ensure_check_in_window_open(window_start, window_end)

    participant, already_checked_in, created = perform_check_in(
        db, event, current_human, occ_start
    )
    return EventCheckInResult(
        participant=EventParticipantPublic.model_validate(participant),
        already_checked_in=already_checked_in,
        created=created,
        event=EventCheckInEvent(
            id=event.id,
            title=event.title,
            cover_url=_check_in_cover_url(event, settings),
            host_display_name=event.host_display_name,
            start_time=window_start,
            end_time=window_end,
            timezone=event.timezone,
            venue_title=event.venue.title if event.venue else None,
            occurrence_start=occ_start,
            popup_slug=popup.slug if popup else "",
        ),
    )


def _check_in_cover_url(event, settings) -> str | None:
    """The image the success screen shows.

    Same fallback chain the portal's event detail applies (own cover, then
    the venue photo, then the popup-wide placeholder), resolved here so the
    landing page needs no second request to render.
    """
    if event.cover_url:
        return event.cover_url
    if event.venue is not None and event.venue.image_url:
        return event.venue.image_url
    return settings.placeholder_url if settings else None


# ---------------------------------------------------------------------------
# Attendance roll call (SIM-106)
#
# Portal: the event's owner, assigned host and collaborators. Backoffice:
# operators. host_display_name is a label and grants nothing. Every rule
# beyond "who is calling" lives in attendance.py, so both surfaces behave
# the same as the QR.
# ---------------------------------------------------------------------------


def _managed_event_for_human(db, event_id: uuid.UUID, current_human, token_payload):
    from app.api.event.crud import events_crud
    from app.services.event_visibility import human_manages_event

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    ensure_api_key_popup(token_payload, event.popup_id)
    if not human_manages_event(event, current_human.id):
        raise reject(
            status.HTTP_403_FORBIDDEN,
            "not_event_manager",
            "Only the event's creator, host or collaborators can take attendance.",
        )
    return event


def _event_for_admin(db, event_id: uuid.UUID):
    from app.api.event.crud import events_crud

    event = events_crud.get(db, event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event not found"
        )
    return event


@router.get(
    "/portal/attendance/{event_id}",
    response_model=AttendanceRoster,
    summary="Private roll call of an event occurrence, for its managers",
    dependencies=[needs("portal:*")],
)
def get_portal_attendance(
    event_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    occurrence_start: datetime | None = None,
) -> AttendanceRoster:
    event = _managed_event_for_human(db, event_id, current_human, token_payload)
    occ = attendance.resolve_attendance_occurrence(event, occurrence_start)
    return attendance.build_roster(db, event, occ)


@router.get(
    "/portal/attendance/{event_id}/lookup",
    response_model=AttendanceLookupResult,
    summary="Find a walk-in by exact email, for the event's managers",
    dependencies=[needs("portal:*")],
)
def lookup_portal_attendee(
    event_id: uuid.UUID,
    email: str,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    occurrence_start: datetime | None = None,
) -> AttendanceLookupResult:
    event = _managed_event_for_human(db, event_id, current_human, token_payload)
    occ = attendance.resolve_attendance_occurrence(event, occurrence_start)
    return attendance.lookup_by_email(db, event, occ, email)


@router.post(
    "/portal/attendance/{event_id}/check-in",
    response_model=ManualCheckInResult,
    summary="Mark someone present from the roll call",
    dependencies=[needs("portal:*")],
)
def portal_manual_check_in(
    event_id: uuid.UUID,
    body: ManualCheckInRequest,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> ManualCheckInResult:
    event = _managed_event_for_human(db, event_id, current_human, token_payload)
    return attendance.manual_check_in(
        db,
        event,
        body.profile_id,
        body.occurrence_start,
        actor_human_id=current_human.id,
        actor_name=human_display_name(current_human),
    )


@router.post(
    "/portal/attendance/{event_id}/void",
    response_model=AttendanceEntry,
    summary="Void someone's check-in, keeping the record",
    dependencies=[needs("portal:*")],
)
def portal_void_check_in(
    event_id: uuid.UUID,
    body: VoidCheckInRequest,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> AttendanceEntry:
    event = _managed_event_for_human(db, event_id, current_human, token_payload)
    return attendance.manual_void(
        db,
        event,
        body.profile_id,
        body.occurrence_start,
        body.reason,
        actor_human_id=current_human.id,
        actor_name=human_display_name(current_human),
    )


@router.get(
    "/attendance/{event_id}",
    response_model=AttendanceRoster,
    summary="Roll call of an event occurrence (backoffice)",
)
def get_attendance(
    event_id: uuid.UUID,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    occurrence_start: datetime | None = None,
) -> AttendanceRoster:
    event = _event_for_admin(db, event_id)
    occ = attendance.resolve_attendance_occurrence(event, occurrence_start)
    return attendance.build_roster(db, event, occ)


@router.get(
    "/attendance/{event_id}/lookup",
    response_model=AttendanceLookupResult,
    summary="Find a walk-in by exact email (backoffice)",
)
def lookup_attendee(
    event_id: uuid.UUID,
    email: str,
    db: AdminOrApiKeySession_EventsRead,
    _: AdminOrApiKey_EventsRead,
    occurrence_start: datetime | None = None,
) -> AttendanceLookupResult:
    event = _event_for_admin(db, event_id)
    occ = attendance.resolve_attendance_occurrence(event, occurrence_start)
    return attendance.lookup_by_email(db, event, occ, email)


@router.post(
    "/attendance/{event_id}/check-in",
    response_model=ManualCheckInResult,
    summary="Mark someone present (backoffice)",
)
def admin_manual_check_in(
    event_id: uuid.UUID,
    body: ManualCheckInRequest,
    db: AdminOrApiKeySession_RsvpWrite,
    current_user: AdminOrApiKey_RsvpWrite,
) -> ManualCheckInResult:
    event = _event_for_admin(db, event_id)
    return attendance.manual_check_in(
        db,
        event,
        body.profile_id,
        body.occurrence_start,
        actor_user_id=current_user.id,
        actor_name=user_display_name(current_user),
    )


@router.post(
    "/attendance/{event_id}/void",
    response_model=AttendanceEntry,
    summary="Void someone's check-in, keeping the record (backoffice)",
)
def admin_void_check_in(
    event_id: uuid.UUID,
    body: VoidCheckInRequest,
    db: AdminOrApiKeySession_RsvpWrite,
    current_user: AdminOrApiKey_RsvpWrite,
) -> AttendanceEntry:
    event = _event_for_admin(db, event_id)
    return attendance.manual_void(
        db,
        event,
        body.profile_id,
        body.occurrence_start,
        body.reason,
        actor_user_id=current_user.id,
        actor_name=user_display_name(current_user),
    )
