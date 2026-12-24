"""Event opacity chokepoint — single projection point for all event-returning endpoints.

Design reference: Design Decision 1d (observation #1461, Revision 2).

``project_event_for`` is the ONLY place in the codebase where the
EventPublic | EventOpaque | None decision is made. Every event-returning
endpoint MUST route through this function.

Decision order (first match wins):
  1. admin or event manager -> EventPublic
  1b. unpublished (draft / archived) popup -> None or opaque availability
  2. draft / pending / rejected -> None or opaque availability
  2b. calendar not open to the viewer -> EventPublic if invited by name, else
      None or opaque availability
  3. visibility != PRIVATE -> EventPublic
  4. group_id IS NOT NULL AND group_id IN viewer_group_ids -> EventPublic
  5. group_id IS NULL AND viewer is in invitee_ids -> EventPublic (invitation-based PRIVATE)
  6. Otherwise:
       mode='listing'      -> None     (caller omits event from results)
       mode='availability' -> EventOpaque (venue conflict, no metadata leaked)

Helpers are intentionally NOT fetched here. Callers pre-compute
``viewer_group_ids`` (one query per request via
``group_crud.get_human_group_ids``) and pass ``invitee_ids`` for
listing endpoints that already have invitation data in scope.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import HTTPException

from app.api.event.schemas import EventOpaque, EventPublic, EventStatus, EventVisibility


def human_manages_event(event, human_id: uuid.UUID) -> bool:
    """Owners, designated hosts and collaborators share management rights."""
    if human_id in (event.owner_id, getattr(event, "host_id", None)):
        return True
    return str(human_id) in {
        str(value) for value in (getattr(event, "collaborator_ids", None) or [])
    }


def ensure_event_visible_to_human(
    db,
    event,
    human,
    *,
    allow_unpublished_popup: bool = False,
    check_calendar_access: bool = True,
) -> None:
    """Apply the same access policy to direct detail, ICS and related resources.

    Check-in is about the event the person is standing at, not about browsing,
    so it leaves out the popup's rules. ``check_calendar_access=False`` skips
    who can open the calendar (the organizer's QR); the roll call also passes
    ``allow_unpublished_popup``, as organizers act there on someone's behalf.
    """
    from app.api.event.crud import invitations_crud
    from app.api.group.crud import groups_crud
    from app.api.popup.models import Popups
    from app.api.popup.status import is_popup_unpublished
    from app.services.calendar_access import open_calendar_ids

    popup = db.get(Popups, event.popup_id)
    popup_unpublished = popup is not None and is_popup_unpublished(popup)
    calendar_closed = (
        check_calendar_access
        and popup is not None
        and not popup_unpublished
        and not open_calendar_ids(db, [popup], human.id)
    )
    private = event.visibility == EventVisibility.PRIVATE
    group_ids = (
        groups_crud.get_human_group_ids(db, human.id, event.popup_id)
        if private and event.group_id is not None
        else set()
    )
    invitees = (
        invitations_crud.list_existing_human_ids(db, event.id)
        if calendar_closed or (private and event.group_id is None)
        else set()
    )
    if (
        project_event_for(
            viewer=human,
            event=event,
            viewer_group_ids=group_ids,
            is_admin_in_popup=False,
            invitee_ids=invitees,
            popup_unpublished=popup_unpublished and not allow_unpublished_popup,
            calendar_closed=calendar_closed,
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Event not found")


def project_event_for(
    *,
    viewer,
    event,
    viewer_group_ids: set[uuid.UUID],
    is_admin_in_popup: bool,
    mode: Literal["listing", "availability"] = "listing",
    invitee_ids: set[uuid.UUID] | None = None,
    popup_unpublished: bool = False,
    calendar_closed: bool = False,
) -> EventPublic | EventOpaque | None:
    """Project an event to a viewer returning EventPublic, EventOpaque, or None.

    Args:
        viewer: The viewing user/human. Must have an ``.id`` attribute.
        event: An Events row (or pseudo-row). Must have visibility, group_id,
               owner_id, id, start_time, end_time, venue_id attributes.
        viewer_group_ids: Set of group UUIDs the viewer belongs to for this popup.
                          Pre-computed by the caller — NOT fetched here.
        is_admin_in_popup: True if the viewer is an admin/superadmin for the
                           popup that owns this event.
        mode: 'listing' to omit hidden events (returns None), or 'availability'
              to expose opaque conflict information (returns EventOpaque).
        invitee_ids: Set of human IDs invited to this event. Required for
                     invitation-based PRIVATE events (group_id IS NULL), and
                     for every event when ``calendar_closed``.
        popup_unpublished: True if the event's popup is draft or archived, which
                           hides its events from everyone but their managers.
        calendar_closed: True if the viewer cannot open the popup's calendar
                         (``calendar_access``), which leaves them the events
                         they manage or were invited to by name.

    Returns:
        EventPublic  — full event detail
        EventOpaque  — conflict skeleton (mode='availability' only)
        None         — event should be omitted (mode='listing' only)
    """
    if is_admin_in_popup or human_manages_event(event, viewer.id):
        return EventPublic.model_validate(event)

    if popup_unpublished:
        return _opaque_or_none(event, mode)

    if event.status in (
        EventStatus.DRAFT,
        EventStatus.PENDING_APPROVAL,
        EventStatus.REJECTED,
    ):
        return _opaque_or_none(event, mode)

    if calendar_closed:
        if viewer.id in (invitee_ids or set()):
            return EventPublic.model_validate(event)
        return _opaque_or_none(event, mode)

    if event.visibility != EventVisibility.PRIVATE:
        return EventPublic.model_validate(event)

    # 4. Group-scoped PRIVATE: membership check
    if event.group_id is not None:
        if event.group_id in viewer_group_ids:
            return EventPublic.model_validate(event)
        # Non-member
        return _opaque_or_none(event, mode)

    # 5. Invitation-based PRIVATE (group_id IS NULL): invitee check
    resolved_invitees: set[uuid.UUID] = invitee_ids or set()
    if viewer.id in resolved_invitees:
        return EventPublic.model_validate(event)

    # 6. Not a member/invitee/owner/admin
    return _opaque_or_none(event, mode)


def _opaque_or_none(
    event, mode: Literal["listing", "availability"]
) -> EventOpaque | None:
    """Return EventOpaque for availability endpoints, None for listing endpoints."""
    if mode == "availability":
        return EventOpaque(
            id=event.id,
            start_time=event.start_time,
            end_time=event.end_time,
            venue_id=event.venue_id,
        )
    return None
