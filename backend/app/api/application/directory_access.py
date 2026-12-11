"""Who may read a popup's attendee directory.

Any portal token carries ``portal:directory:read`` and anyone can create a
portal human with just an email, so the permission alone does not protect the
directory: every endpoint that exposes directory data must also call
``ensure_directory_viewer``, on every request and before the shared
directory cache.
"""

import uuid

from fastapi import HTTPException, status
from sqlmodel import Session

from app.api.application.crud import applications_crud
from app.api.human.models import Humans

DIRECTORY_ACCESS_DENIED_DETAIL = (
    "The attendee directory is only available to participants of this popup."
)


def ensure_directory_viewer(db: Session, popup_id: uuid.UUID, human: Humans) -> None:
    """Reject callers who do not participate in the popup (403).

    Participation means an active ticket or an accepted application in this
    popup (see ``applications_crud.can_view_directory``).

    Answers 403 rather than 404: whether a popup has a directory is public
    (``show_attendee_directory`` is part of the portal popup payload), so a
    404 would hide nothing, and a distinct 403 lets the portal explain why.
    """
    if not applications_crud.can_view_directory(
        db, tenant_id=human.tenant_id, popup_id=popup_id, human_id=human.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=DIRECTORY_ACCESS_DENIED_DETAIL,
        )
