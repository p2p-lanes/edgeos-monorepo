import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.event.schemas import EventPublic
from app.api.popup.guards import (
    CallerToken,
    ensure_api_key_popup,
    get_popup_or_404,
    get_published_popup_or_404,
)
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.api.track import crud
from app.api.track.schemas import TrackCreate, TrackPublic, TrackUpdate
from app.core.dependencies.users import (
    AdminOrApiKey_TracksRead,
    AdminOrApiKey_TracksWrite,
    AdminOrApiKeySession_TracksRead,
    AdminOrApiKeySession_TracksWrite,
    CurrentHuman,
    HumanTenantSession,
)
from app.services.calendar_access import CalendarView, calendar_view_or_404

router = APIRouter(prefix="/tracks", tags=["tracks"])


# ---------------------------------------------------------------------------
# Backoffice
# ---------------------------------------------------------------------------


@router.get("", response_model=ListModel[TrackPublic])
def list_tracks(
    db: AdminOrApiKeySession_TracksRead,
    _: AdminOrApiKey_TracksRead,
    popup_id: uuid.UUID | None = None,
    search: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[TrackPublic]:
    if popup_id:
        tracks, total = crud.tracks_crud.find_by_popup(
            db,
            popup_id=popup_id,
            skip=skip,
            limit=limit,
            search=search,
        )
    else:
        tracks, total = crud.tracks_crud.find(
            db,
            skip=skip,
            limit=limit,
            search=search,
            search_fields=["name"],
        )
    return ListModel[TrackPublic](
        results=[TrackPublic.model_validate(t) for t in tracks],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/{track_id}", response_model=TrackPublic)
def get_track(
    track_id: uuid.UUID,
    db: AdminOrApiKeySession_TracksRead,
    _: AdminOrApiKey_TracksRead,
) -> TrackPublic:
    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    return TrackPublic.model_validate(track)


@router.post("", response_model=TrackPublic, status_code=status.HTTP_201_CREATED)
def create_track(
    track_in: TrackCreate,
    db: AdminOrApiKeySession_TracksWrite,
    current_user: AdminOrApiKey_TracksWrite,
) -> TrackPublic:
    from app.api.popup.crud import popups_crud
    from app.api.shared.enums import UserRole
    from app.api.track.models import Tracks

    popup = popups_crud.get(db, track_in.popup_id)
    if not popup:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Popup not found"
        )

    tenant_id = (
        popup.tenant_id
        if current_user.role == UserRole.SUPERADMIN
        else current_user.tenant_id
    )
    track = Tracks(
        tenant_id=tenant_id,
        popup_id=track_in.popup_id,
        name=track_in.name,
        description=track_in.description,
        topic=track_in.topic,
    )
    db.add(track)
    db.commit()
    db.refresh(track)
    return TrackPublic.model_validate(track)


@router.patch("/{track_id}", response_model=TrackPublic)
def update_track(
    track_id: uuid.UUID,
    track_in: TrackUpdate,
    db: AdminOrApiKeySession_TracksWrite,
    _: AdminOrApiKey_TracksWrite,
) -> TrackPublic:
    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    updated = crud.tracks_crud.update(db, track, track_in)
    return TrackPublic.model_validate(updated)


@router.delete("/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_track(
    track_id: uuid.UUID,
    db: AdminOrApiKeySession_TracksWrite,
    _: AdminOrApiKey_TracksWrite,
) -> None:
    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    crud.tracks_crud.delete(db, track)


@router.get("/{track_id}/events", response_model=ListModel[EventPublic])
def list_track_events(
    track_id: uuid.UUID,
    db: AdminOrApiKeySession_TracksRead,
    _: AdminOrApiKey_TracksRead,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[EventPublic]:
    from app.api.event.crud import events_crud

    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )

    events, total = events_crud.find_by_popup(
        db,
        popup_id=track.popup_id,
        track_ids=[track_id],
        skip=skip,
        limit=limit,
    )
    return ListModel[EventPublic](
        results=[EventPublic.model_validate(e) for e in events],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


# ---------------------------------------------------------------------------
# Portal (public — anyone can see all tracks and their events)
# ---------------------------------------------------------------------------


@router.get("/portal/tracks", response_model=ListModel[TrackPublic])
def list_portal_tracks(
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    popup_id: uuid.UUID,
    search: str | None = None,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[TrackPublic]:
    ensure_api_key_popup(token_payload, popup_id)
    calendar_view_or_404(db, get_popup_or_404(db, popup_id), current_human.id)
    tracks, total = crud.tracks_crud.find_by_popup(
        db,
        popup_id=popup_id,
        skip=skip,
        limit=limit,
        search=search,
    )
    return ListModel[TrackPublic](
        results=[TrackPublic.model_validate(t) for t in tracks],
        paging=Paging(offset=skip, limit=limit, total=total),
    )


@router.get("/portal/tracks/{track_id}", response_model=TrackPublic)
def get_portal_track(
    track_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
) -> TrackPublic:
    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    ensure_api_key_popup(token_payload, track.popup_id)
    calendar_view_or_404(db, get_popup_or_404(db, track.popup_id), current_human.id)
    return TrackPublic.model_validate(track)


@router.get(
    "/portal/tracks/{track_id}/events",
    response_model=ListModel[EventPublic],
)
def list_portal_track_events(
    track_id: uuid.UUID,
    db: HumanTenantSession,
    current_human: CurrentHuman,
    token_payload: CallerToken,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
) -> ListModel[EventPublic]:
    from app.api.event.crud import events_crud
    from app.api.event.schemas import EventStatus, EventVisibility

    track = crud.tracks_crud.get(db, track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Track not found"
        )
    ensure_api_key_popup(token_payload, track.popup_id)
    popup = get_published_popup_or_404(db, track.popup_id)
    view = calendar_view_or_404(db, popup, current_human.id)

    # Track views are public — hide private events only. Unlisted events are
    # visible in the track view because the track itself acts as a soft share.
    # Filtering in the query (not in Python) keeps the paging total correct.
    events, total = events_crud.find_by_popup(
        db,
        popup_id=track.popup_id,
        track_ids=[track_id],
        event_status=EventStatus.PUBLISHED,
        exclude_visibility=[EventVisibility.PRIVATE],
        managed_by_human_id=None if view == CalendarView.full else current_human.id,
        skip=skip,
        limit=limit,
    )
    return ListModel[EventPublic](
        results=[EventPublic.model_validate(e) for e in events],
        paging=Paging(offset=skip, limit=limit, total=total),
    )
