"""iTIP (RFC 5546) dispatch helpers for event lifecycle emails.

Every entry point is best-effort: we log on failure and swallow the
exception so a broken SMTP never blocks the underlying mutation.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from loguru import logger

from app.core.config import settings
from app.services.email import (
    EventCancelledContext,
    EventInvitationContext,
    EventRsvpCancelledContext,
    EventUpdatedContext,
    get_email_service,
)
from app.services.email.templates import EventChangeRow
from app.services.event_datetime import format_event_when, format_event_when_range
from app.services.ical import build_event_ics


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_event_over(
    event, occurrence_start: datetime | None = None, *, now: datetime | None = None
) -> bool:
    """Whether nothing is left to attend, so a calendar notice would be noise.

    With ``occurrence_start``, answers for that instance. Without it, a
    recurring series is over only once it has no instance left to finish.
    """
    from app.api.event.recurrence import expand, parse_rrule

    if event.start_time is None or event.end_time is None:
        return False
    now = now or datetime.now(UTC)
    start, end = _aware(event.start_time), _aware(event.end_time)
    if occurrence_start is not None:
        return _aware(occurrence_start) + (end - start) < now
    if end >= now:
        return False
    try:
        rule = parse_rrule(event.rrule)
    except ValueError:
        # An unreadable rule cannot prove the series is over.
        return False
    if rule is None:
        return True
    return not expand(
        dtstart=start,
        rule=rule,
        window_start=now - (end - start),
        exdates=list(event.recurrence_exdates or []),
        max_occurrences=1,
        timezone=event.timezone,
    )


def _gather_from_group_members(db, event) -> list[dict[str, Any]]:
    """Resolve iTIP recipients from group membership.

    Used for group-scoped PRIVATE events (event.group_id IS NOT NULL).
    Email-only whitelist entries (human_id IS NULL) are intentionally skipped:
    they have no human account to correlate a calendar invite with.
    """
    from sqlmodel import select

    from app.api.group.models import GroupMembers
    from app.api.human.models import Humans

    rows: list[dict[str, Any]] = []
    seen: set[uuid.UUID] = set()

    member_rows = list(
        db.exec(
            select(Humans)
            .join(GroupMembers, GroupMembers.human_id == Humans.id)
            .where(GroupMembers.group_id == event.group_id)
            .where(GroupMembers.human_id.is_not(None))  # type: ignore[union-attr]
        ).all()
    )
    for h in member_rows:
        if not h.email or h.id in seen:
            continue
        seen.add(h.id)
        rows.append(
            {
                "human_id": h.id,
                "email": h.email,
                "first_name": h.first_name or "",
                "occurrence_start": None,
            }
        )
    return rows


def _filter_ineligible_rsvpers(
    db, event, recipients: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Recheck RSVPs without turning an initial invitation into a ticket gate."""
    from app.api.event_participant.crud import event_participants_crud

    rsvpers = event_participants_crud.active_profile_ids(db, event.id)
    audience = {r["human_id"] for r in recipients} & rsvpers
    eligibility = event_participants_crud.eligibility_by_human(
        db, event.popup_id, audience
    )
    return [
        r
        for r in recipients
        if r["human_id"] not in eligibility or eligibility[r["human_id"]].allowed
    ]


def gather_event_recipients(
    db,
    event,
    *,
    occurrence_start: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return attendees for iTIP updates as ``(human, occurrence)`` rows.

    Branching logic (per design Decision 1h):
    - PRIVATE + group_id IS NOT NULL: recipients are current group members
      resolved to humans (email-only whitelist rows skipped).
    - PRIVATE + group_id IS NULL: recipients are explicit EventInvitations
      rows (current behavior, unchanged).
    - Non-PRIVATE: active participants only (current behavior, unchanged).

    Each participant row keeps its own ``occurrence_start`` so the
    per-recipient ICS can carry a matching ``RECURRENCE-ID`` and correlate
    updates with the calendar entry the user already has.

    The same human can show up multiple times if they RSVPd to several
    occurrences of a recurring series — we want one email per
    (human, occurrence) so each entry on their calendar is updated.
    Invitations and participants for the same human are deduped only when
    their occurrence_start matches.

    When ``occurrence_start`` is provided, the result is restricted to
    participants RSVPd to that exact instance — used by the per-occurrence
    CANCEL flow (skip / detach).
    """
    from sqlmodel import select

    from app.api.event.models import EventInvitations
    from app.api.event.schemas import EventVisibility
    from app.api.event_participant.models import EventParticipants
    from app.api.event_participant.schemas import ParticipantStatus
    from app.api.human.models import Humans

    rows: list[dict[str, Any]] = []
    seen: set[tuple[uuid.UUID, datetime | None]] = set()

    if occurrence_start is None:
        # Groups-rework (Decision 1h): branch on group_id for PRIVATE events.
        event_visibility = getattr(event, "visibility", None)
        event_group_id = getattr(event, "group_id", None)

        if event_visibility == EventVisibility.PRIVATE and event_group_id is not None:
            # Group-scoped PRIVATE: iTIP goes to group members.
            return _filter_ineligible_rsvpers(
                db, event, _gather_from_group_members(db, event)
            )

        # Invitation-based PRIVATE or non-PRIVATE: use EventInvitations.
        invited_rows = list(
            db.exec(
                select(Humans)
                .join(EventInvitations, EventInvitations.human_id == Humans.id)
                .where(EventInvitations.event_id == event.id)
            ).all()
        )
        for h in invited_rows:
            if not h.email:
                continue
            key = (h.id, None)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {
                    "human_id": h.id,
                    "email": h.email,
                    "first_name": h.first_name or "",
                    "occurrence_start": None,
                }
            )

    participant_q = (
        select(Humans, EventParticipants.occurrence_start)
        .join(EventParticipants, EventParticipants.profile_id == Humans.id)
        .where(EventParticipants.event_id == event.id)
        .where(EventParticipants.status != ParticipantStatus.CANCELLED)
    )
    if occurrence_start is not None:
        participant_q = participant_q.where(
            EventParticipants.occurrence_start == occurrence_start
        )
    participant_rows = list(db.exec(participant_q).all())
    for h, occ in participant_rows:
        if not h.email:
            continue
        key = (h.id, occ)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "human_id": h.id,
                "email": h.email,
                "first_name": h.first_name or "",
                "occurrence_start": occ,
            }
        )

    return _filter_ineligible_rsvpers(db, event, rows)


async def send_event_itip(
    db,
    event,
    recipients: list[dict[str, Any]],
    *,
    method: str = "REQUEST",
    occurrence_start: datetime | None = None,
    is_self_rsvp: bool = False,
    is_update: bool = False,
    changes: dict[str, dict[str, str]] | None = None,
) -> None:
    """Send an iTIP REQUEST or CANCEL email to each recipient.

    The ICS is rebuilt per recipient so the ATTENDEE line addresses them
    individually — iTIP requires this for Gmail / Apple Mail / Outlook to
    correlate incoming updates with the original invitation. SEQUENCE is
    read from ``event.ical_sequence``; caller is responsible for bumping
    it before dispatching an update/cancel.

    The per-recipient ``occurrence_start`` (if any) takes precedence over
    the call-level ``occurrence_start`` argument, so a single dispatch can
    fan out per-occurrence updates: each recipient's ICS carries the
    ``RECURRENCE-ID`` matching the instance they originally RSVPd to,
    keeping the master UID stable so calendars patch the existing entry
    in place. The call-level ``occurrence_start`` is the fallback used
    when a recipient row didn't carry one (e.g. one-off send to a single
    address from the RSVP flow, or per-occurrence CANCEL broadcasts).

    When ``is_update`` is true, the email reads as a change notification
    (subject and heading flip to "The event has been updated") and
    ``changes`` is rendered as a before/after diff list à la Google
    Calendar update mails.
    """
    if not recipients:
        return

    if not settings.emails_enabled:
        logger.info("Email disabled; skipping iTIP {} for event {}", method, event.id)
        return

    popup = getattr(event, "popup", None)
    popup_name = popup.name if popup else ""
    popup_slug = getattr(popup, "slug", None) if popup else None
    venue_title = getattr(getattr(event, "venue", None), "title", "") or ""

    event_url = ""
    if popup_slug and popup and popup.tenant:
        from app.api.tenant.utils import get_portal_url

        portal_base = get_portal_url(popup.tenant)
        event_url = f"{portal_base.rstrip('/')}/portal/{popup_slug}/events/{event.id}"

    service = get_email_service()
    from_address = popup.tenant.sender_email if popup and popup.tenant else None
    from_name = popup.tenant.sender_name if popup and popup.tenant else None
    # ORGANIZER must always be present and match the actual From, or clients
    # (Gmail especially) treat the REQUEST as malformed / from a different
    # organiser and silently refuse to update the existing entry. The email
    # service sends from ``from_address or settings.SENDER_EMAIL``, so mirror
    # that exact resolution so ORGANIZER == From in every case.
    organizer_email = from_address or settings.SENDER_EMAIL
    organizer_name = from_name or popup_name or None

    is_cancelled = method == "CANCEL"
    # A self-RSVP cancellation reuses the iTIP CANCEL method (so the entry
    # leaves the recipient's calendar) but must NOT read as an event
    # cancellation — the event still exists, only this registration was
    # withdrawn. Organiser-driven cancellations leave is_self_rsvp False.
    is_self_cancel = is_cancelled and is_self_rsvp
    if is_self_cancel:
        subject = f"Your registration was cancelled: {event.title or 'an event'}"
        if popup_name:
            subject += f" — {popup_name}"
    elif is_cancelled:
        subject = f"Event cancelled: {event.title or 'an event'}"
        if popup_name:
            subject += f" — {popup_name}"
    elif is_update:
        subject = f"The event has been updated: {event.title or 'an event'}"
        if popup_name:
            subject += f" — {popup_name}"
    elif is_self_rsvp:
        subject = f"You're in! {event.title or 'an event'}"
        if popup_name:
            subject += f" — {popup_name}"
    else:
        subject = f"You're invited to {event.title or 'an event'}"
        if popup_name:
            subject += f" — {popup_name}"

    for r in recipients:
        # Per-recipient occurrence wins (a recurring-event RSVPer is bound
        # to a specific instance), with the call-level value as fallback.
        recipient_occurrence = r.get("occurrence_start") or occurrence_start
        if recipient_occurrence and event.start_time and event.end_time:
            # For one occurrence of a recurring series, mirror what the ICS
            # does: shift the master duration onto the occurrence start.
            # The occurrence instant is UTC; the master's tz localizes it.
            duration = event.end_time - event.start_time
            when = format_event_when_range(
                recipient_occurrence,
                recipient_occurrence + duration,
                event.timezone,
            )
        elif recipient_occurrence:
            when = format_event_when(recipient_occurrence, event.timezone)
        else:
            when = format_event_when_range(
                event.start_time, event.end_time, event.timezone
            )
        try:
            ics_body = build_event_ics(
                event,
                recipient_email=r["email"],
                recipient_name=r["first_name"] or None,
                organizer_email=organizer_email,
                organizer_name=organizer_name,
                event_url=event_url or None,
                method=method,
                sequence=int(getattr(event, "ical_sequence", 0)),
                occurrence_start=recipient_occurrence,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Failed to build iTIP body for event {} / {}: {}",
                event.id,
                r["email"],
                exc,
            )
            ics_body = None

        try:
            if is_self_cancel:
                await service.send_event_rsvp_cancelled(
                    to=r["email"],
                    subject=subject,
                    context=EventRsvpCancelledContext(
                        first_name=r["first_name"],
                        event_title=event.title or "",
                        popup_name=popup_name,
                        event_when=when,
                        venue_title=venue_title,
                        event_url=event_url,
                    ),
                    from_address=from_address,
                    from_name=from_name,
                    popup_id=event.popup_id,
                    db_session=db,
                    ical_body=ics_body,
                )
            elif is_cancelled:
                await service.send_event_cancelled(
                    to=r["email"],
                    subject=subject,
                    context=EventCancelledContext(
                        first_name=r["first_name"],
                        event_title=event.title or "",
                        popup_name=popup_name,
                        event_when=when,
                        venue_title=venue_title,
                    ),
                    from_address=from_address,
                    from_name=from_name,
                    popup_id=event.popup_id,
                    db_session=db,
                    ical_body=ics_body,
                )
            elif is_update:
                await service.send_event_updated(
                    to=r["email"],
                    subject=subject,
                    context=EventUpdatedContext(
                        first_name=r["first_name"],
                        event_title=event.title or "",
                        popup_name=popup_name,
                        event_when=when,
                        venue_title=venue_title,
                        event_url=event_url,
                        changes={
                            k: EventChangeRow(**v) for k, v in (changes or {}).items()
                        },
                    ),
                    from_address=from_address,
                    from_name=from_name,
                    popup_id=event.popup_id,
                    db_session=db,
                    ical_body=ics_body,
                )
            else:
                await service.send_event_invitation(
                    to=r["email"],
                    subject=subject,
                    context=EventInvitationContext(
                        first_name=r["first_name"],
                        event_title=event.title or "",
                        popup_name=popup_name,
                        event_when=when,
                        venue_title=venue_title,
                        event_url=event_url,
                    ),
                    from_address=from_address,
                    from_name=from_name,
                    popup_id=event.popup_id,
                    db_session=db,
                    ical_body=ics_body,
                    ical_method=method,
                )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Failed to send iTIP {} to {}: {}", method, r["email"], exc)


def _without_finished(event, recipients: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop recipients whose own instance is over (each distinct one read once)."""
    over = {
        occ: is_event_over(event, occ)
        for occ in {r.get("occurrence_start") for r in recipients}
    }
    return [r for r in recipients if not over[r.get("occurrence_start")]]


async def bump_and_dispatch_update(
    db,
    event,
    *,
    before: dict | None = None,
) -> None:
    """Increment ``ical_sequence`` and re-send REQUEST to all attendees.

    When ``before`` is supplied, a human-readable diff is rendered into
    the update email body so recipients see *what* changed (Google
    Calendar style), not just that something did.

    Nobody is told about changes to something already over. An event moved
    from the future into the past still notifies: people expect to attend it.
    """
    event.ical_sequence = int(event.ical_sequence or 0) + 1
    db.add(event)
    db.commit()
    db.refresh(event)
    recipients = gather_event_recipients(db, event)
    old_end = (before or {}).get("end_time")
    if old_end is None or _aware(old_end) < datetime.now(UTC):
        recipients = _without_finished(event, recipients)
    changes = summarize_event_changes(db, before, event) if before else {}
    await send_event_itip(
        db,
        event,
        recipients,
        method="REQUEST",
        is_update=True,
        changes=changes,
    )


def _venue_name(db, venue_id) -> str:
    if venue_id is None:
        return "—"
    try:
        from app.api.event_venue.models import EventVenues

        venue = db.get(EventVenues, venue_id)
        return (venue.title if venue else None) or "—"
    except Exception:  # pragma: no cover - defensive
        return "—"


def summarize_event_changes(db, before: dict, after) -> dict[str, dict[str, str]]:
    """Return ``{row_key: {before, after}}`` for fields that changed.

    Row keys mirror the rows the email template renders so each diff
    entry can highlight its corresponding row in place:

    - ``event``    → title change
    - ``time``     → start/end change (combined into a single time range)
    - ``location`` → venue change

    Every row is included when its source fields are available. This keeps
    all before/after variables available to custom templates; the built-in
    template can still choose which rows to highlight by comparing values.
    """
    changes: dict[str, dict[str, str]] = {}

    if "title" in before:
        old, new = before.get("title"), getattr(after, "title", None)
        changes["event"] = {"before": old or "—", "after": new or "—"}

    if "start_time" in before or "end_time" in before:
        old_start = before.get("start_time", getattr(after, "start_time", None))
        old_end = before.get("end_time", getattr(after, "end_time", None))
        new_start = getattr(after, "start_time", None)
        new_end = getattr(after, "end_time", None)
        tz = getattr(after, "timezone", None)
        changes["time"] = {
            "before": format_event_when_range(old_start, old_end, tz),
            "after": format_event_when_range(new_start, new_end, tz),
        }

    location_fields = (
        "venue_id",
        "custom_location_name",
        "custom_location_url",
        "meeting_url",
    )
    if any(field in before for field in location_fields):
        old_location = before.get("custom_location_name") or (
            _venue_name(db, before.get("venue_id"))
            if before.get("venue_id")
            else before.get("meeting_url")
        )
        new_location = getattr(after, "custom_location_name", None) or (
            _venue_name(db, getattr(after, "venue_id", None))
            if getattr(after, "venue_id", None)
            else getattr(after, "meeting_url", None)
        )
        old_location = old_location or "—"
        new_location = new_location or "—"
        changes["location"] = {
            "before": old_location,
            "after": new_location,
        }

    return changes


async def bump_and_dispatch_cancel(
    db,
    event,
    *,
    occurrence_start: datetime | None = None,
) -> None:
    """Increment ``ical_sequence`` and broadcast CANCEL to attendees.

    When ``occurrence_start`` is provided, only RSVPers bound to that
    specific instance are notified, and the per-recipient ICS carries a
    matching ``RECURRENCE-ID`` so calendars remove just that instance
    instead of the whole series. Used by the skip / detach flows.

    RSVPs to something already over get no notice.
    """
    event.ical_sequence = int(event.ical_sequence or 0) + 1
    db.add(event)
    db.commit()
    db.refresh(event)
    recipients = _without_finished(
        event, gather_event_recipients(db, event, occurrence_start=occurrence_start)
    )
    await send_event_itip(
        db,
        event,
        recipients,
        method="CANCEL",
        occurrence_start=occurrence_start,
    )


def calendar_fields_changed(before: dict, after) -> bool:
    """True if a change to ``after`` modifies what iTIP clients display.

    ``before`` is a snapshot dict captured before the update; ``after`` is
    the refreshed Events row. We bump SEQUENCE when any of these differ.
    """
    fields = (
        "title",
        "start_time",
        "end_time",
        "venue_id",
        "custom_location_name",
        "custom_location_url",
        # Also material for what the calendar entry shows / when it recurs:
        "meeting_url",  # the join link for online events (rendered as LOCATION)
        "content",  # description
        "timezone",
        "rrule",
        "recurrence_exdates",
    )
    for f in fields:
        # Only compare fields the caller actually snapshotted, so a partial
        # ``before`` dict never reports a spurious change.
        if f in before and before[f] != getattr(after, f, None):
            return True
    return False


async def send_itip_to_single_recipient(
    db,
    event,
    *,
    email: str,
    first_name: str,
    human_id: uuid.UUID,
    method: str = "REQUEST",
    occurrence_start: datetime | None = None,
    is_self_rsvp: bool = False,
) -> None:
    """Convenience wrapper: send a single iTIP email (e.g. RSVP confirmation).

    Does NOT bump SEQUENCE — RSVPing or cancelling your own participation
    doesn't change the event itself, we're just (re-)delivering the
    current invitation to one person.

    ``occurrence_start`` shifts the calendar entry to a specific occurrence
    of a recurring event (used by the portal RSVP flow).

    ``is_self_rsvp`` flips the email copy from organiser-style invitation
    ("You're invited") to attendee-side confirmation ("You're in!").
    """
    await send_event_itip(
        db,
        event,
        [
            {
                "email": email,
                "first_name": first_name,
                "human_id": human_id,
                "occurrence_start": occurrence_start,
            }
        ],
        method=method,
        occurrence_start=occurrence_start,
        is_self_rsvp=is_self_rsvp,
    )
