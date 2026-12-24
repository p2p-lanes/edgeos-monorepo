"""Who can open a popup's event calendar.

``Popups.calendar_access`` sets the audience, from widest to narrowest:

- ``public``: anyone, signed in or not.
- ``signed_in``: any human of the organization.
- ``accepted``: an accepted application (in any flow) or an active ticket. The
  ticket counts too because people get tickets without applying: direct sales,
  companions, grants.
- ``ticket``: an active ticket.
- ``closed``: nobody in the portal.

It applies to active and ended popups. Draft and archived ones are closed
whatever the setting says (``app.api.popup.status.is_popup_unpublished``).

Two things reach past the setting, one event at a time: people keep seeing the
events they manage (owner, host, collaborator) and the events they were invited
to by name. Someone with only that has a ``partial`` view of the calendar.
Per-event visibility (private, unlisted) applies on top, and the backoffice is
not affected.
"""

import uuid
from collections.abc import Iterable, Sequence
from enum import StrEnum

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlmodel import Session, col, select

from app.api.popup.models import Popups
from app.api.popup.schemas import CalendarAccess
from app.api.popup.status import is_popup_unpublished


class CalendarView(StrEnum):
    full = "full"
    partial = "partial"
    none = "none"


def is_calendar_public(popup: Popups) -> bool:
    """Whether someone who is not signed in can read the calendar."""
    return (
        not is_popup_unpublished(popup)
        and popup.calendar_access == CalendarAccess.public
    )


def open_calendar_ids(
    session: Session, popups: Iterable[Popups], human_id: uuid.UUID
) -> set[uuid.UUID]:
    """The popups whose whole calendar this human can open.

    At most two queries for any number of popups, and none for the popups
    whose calendar does not depend on who is asking.
    """
    result: set[uuid.UUID] = set()
    by_ticket: set[uuid.UUID] = set()
    by_application: set[uuid.UUID] = set()
    for popup in popups:
        if is_popup_unpublished(popup):
            continue
        access = popup.calendar_access
        if access in (CalendarAccess.public, CalendarAccess.signed_in):
            result.add(popup.id)
        elif access == CalendarAccess.accepted:
            by_application.add(popup.id)
        elif access == CalendarAccess.ticket:
            by_ticket.add(popup.id)

    if by_application:
        from app.api.application.crud import applications_crud
        from app.api.application.schemas import ApplicationStatus

        statuses = applications_crud.statuses_by_human_popups(
            session, human_id, list(by_application)
        )
        accepted = {
            popup_id
            for popup_id, value in statuses.items()
            if value == ApplicationStatus.ACCEPTED.value
        }
        result |= accepted
        by_ticket |= by_application - accepted
    if by_ticket:
        from app.api.human.crud import humans_crud

        result |= humans_crud.popups_with_active_ticket(session, human_id, by_ticket)
    return result


def _reachable_event_popup_ids(
    session: Session, popups: Sequence[Popups], human_id: uuid.UUID
) -> set[uuid.UUID]:
    """Popups holding an event this human manages or was invited to by name.

    An invitation does not count in an unpublished popup, where only managers
    see events.
    """
    from app.api.event.models import EventInvitations, Events

    ids = [popup.id for popup in popups]
    if not ids:
        return set()
    managed = select(Events.popup_id).where(
        col(Events.popup_id).in_(ids),
        or_(
            col(Events.owner_id) == human_id,
            col(Events.host_id) == human_id,
            col(Events.collaborator_ids).any(human_id),
        ),
    )
    reachable = set(session.exec(managed.distinct()).all())
    published = [popup.id for popup in popups if not is_popup_unpublished(popup)]
    if published:
        invited = (
            select(Events.popup_id)
            .join(EventInvitations, col(EventInvitations.event_id) == Events.id)
            .where(
                EventInvitations.human_id == human_id,
                col(Events.popup_id).in_(published),
            )
        )
        reachable |= set(session.exec(invited.distinct()).all())
    return reachable


def calendar_views(
    session: Session, popups: Sequence[Popups], human_id: uuid.UUID
) -> dict[uuid.UUID, CalendarView]:
    """How much of each popup's calendar this human can see."""
    full = open_calendar_ids(session, popups, human_id)
    partial = _reachable_event_popup_ids(
        session, [popup for popup in popups if popup.id not in full], human_id
    )
    return {
        popup.id: CalendarView.full
        if popup.id in full
        else CalendarView.partial
        if popup.id in partial
        else CalendarView.none
        for popup in popups
    }


def calendar_view_or_404(
    session: Session, popup: Popups, human_id: uuid.UUID
) -> CalendarView:
    """The human's view, or the 404 of a popup that does not exist for them."""
    view = calendar_views(session, [popup], human_id)[popup.id]
    if view == CalendarView.none:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Popup not found"
        )
    return view
