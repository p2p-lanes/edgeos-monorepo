"""Write guards shared by popup-scoped portal endpoints.

Lives in the popup package (not ``core``) so routers can import it without
pulling API modules into ``app.core.security``.
"""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlmodel import Session

from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.popup.status import is_popup_ended, is_popup_unpublished
from app.core.security import TokenPayload, get_token_payload

# Convenience annotation so portal routes can receive the resolved token
# payload (JWT or API key) and pass it to the popup guards below.
CallerToken = Annotated[TokenPayload, Depends(get_token_payload)]


def ensure_popup_writable(popup: Popups | None) -> None:
    """Reject portal mutations on ended popups (recap mode is read-only).

    Ended means ``is_popup_ended``: stored as ended, or active and past its
    last day in its own timezone. Applies to both portal JWT humans and API-key callers, which share the
    same ``/portal`` endpoints. Backoffice/admin endpoints stay writable.
    """
    if popup is not None and is_popup_ended(popup):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This popup has ended and is read-only.",
        )


def ensure_popup_events_writable(popup: Popups | None) -> None:
    """Reject portal changes to the events of ended or unpublished popups.

    Wider than ``ensure_popup_writable``: a draft or archived popup is not
    offered in the portal, so nobody can create, change or RSVP to its events
    there, even when it already holds events (for example past ones loaded by
    an organizer). Backoffice endpoints stay writable.
    """
    ensure_popup_writable(popup)
    if popup is not None and is_popup_unpublished(popup):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This popup is not published.",
        )


def ensure_popup_takes_attendance(popup: Popups | None) -> None:
    """Reject event check-ins on a popup an organizer closed (``status = ended``).

    Narrower than ``ensure_popup_writable`` on purpose: a popup that is only
    past its last day keeps taking attendance, and each event's own check-in
    window decides. An event on the last day can run, or keep its check-in
    window open, past local midnight, when the popup already reads as ended.
    """
    if popup is not None and popup.status == PopupStatus.ended:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This popup has ended and is read-only.",
        )


def ensure_popup_link_active(popup: Popups | None) -> None:
    """Invalidate group/invite/referral share links on ended popups (410 Gone).

    Distinct from ``ensure_popup_writable`` (403): a shared link that lands on
    an ended popup is treated as no longer valid rather than merely read-only,
    so its preview and redemption both fail. ``no-store`` keeps a browser from
    caching the 410 if the popup is later reactivated.
    """
    if popup is not None and is_popup_ended(popup):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This popup has ended and this link is no longer available.",
            headers={"Cache-Control": "no-store"},
        )


def is_popup_scoped_api_key(token_payload: TokenPayload) -> bool:
    """True when the caller authenticated with a human-owned (portal) API key.

    Admin-owned keys (token_type="user") are tenant-scoped, governed by
    CurrentAdminOrApiKey, and never popup-bound.
    """
    return bool(token_payload.via_api_key) and token_payload.token_type == "human"


def ensure_api_key_popup(
    token_payload: TokenPayload, popup_id: uuid.UUID | None
) -> None:
    """Reject popup-scoped API-key calls that target a different popup.

    No-op for JWT sessions and admin keys. For human-owned keys the request's
    popup must match the key's binding; a key without a binding (legacy row)
    or a request whose popup could not be resolved fails closed.
    """
    if not is_popup_scoped_api_key(token_payload):
        return
    if (
        token_payload.popup_id is None
        or popup_id is None
        or token_payload.popup_id != popup_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key does not have access to this popup.",
        )


def resolve_api_key_popup_filter(
    token_payload: TokenPayload, popup_id: uuid.UUID | None
) -> uuid.UUID | None:
    """Popup filter for list endpoints with an optional ``popup_id`` param.

    JWT sessions keep whatever filter they asked for. Popup-scoped API keys
    are forced onto their own popup: an explicit mismatching filter raises
    403, and an omitted filter is replaced by the key's popup so a key can
    never read tenant-wide data.
    """
    if not is_popup_scoped_api_key(token_payload):
        return popup_id
    if popup_id is not None:
        ensure_api_key_popup(token_payload, popup_id)
        return popup_id
    if token_payload.popup_id is None:
        # Legacy key without a popup binding — fail closed.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key does not have access to this popup.",
        )
    return token_payload.popup_id


def get_popup_or_404(db: Session, popup_id: uuid.UUID) -> Popups:
    """Load a popup through a tenant-scoped session, or raise 404.

    ``db`` must be a ``TenantSession`` or ``HumanTenantSession``: tenant RLS
    hides other organizations' popups, so a foreign id is indistinguishable
    from a missing one. Popup-scoped endpoints call this before reading child
    rows, so they answer 404 like ``GET /popups/{id}`` instead of an empty 200
    that confirms the id exists.
    """
    popup = db.get(Popups, popup_id)
    if popup is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )
    return popup


def get_published_popup_or_404(db: Session, popup_id: uuid.UUID) -> Popups:
    """``get_popup_or_404``, answering 404 for draft and archived popups too."""
    popup = get_popup_or_404(db, popup_id)
    if is_popup_unpublished(popup):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Popup not found",
        )
    return popup
