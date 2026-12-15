"""GET /popups/portal/list against a realistic tenant.

Every item the list returns must equal what the detail route
(``/popups/portal/{slug}``) returns for the same popup and language: that
route resolves one popup at a time through the single-popup access ladder and
serializer, so it is the reference the list's batched path is held to. The
set and order of items follow the visibility rules: open popups, then ended
popups the human participated in, each side newest first.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.api_key import crud as api_key_crud
from app.api.popup.models import Popups
from app.core.security import create_access_token
from tests.api.popup._portal_list_seed import LADDER, PortalTenant, seed_portal_tenant

LIST_URL = "/api/v1/popups/portal/list"


@pytest.fixture(scope="module")
def seeded(db: Session) -> PortalTenant:
    # Enough ended popups to cover every rung of the ladder twice.
    return seed_portal_tenant(db, 2 * len(LADDER) * 2 + 4)


def _headers(human_id: uuid.UUID, lang: str | None) -> dict[str, str]:
    token = create_access_token(subject=human_id, token_type="human")
    headers = {"Authorization": f"Bearer {token}"}
    if lang:
        headers["Accept-Language"] = lang
    return headers


def _expected_ids(
    db: Session, seeded: PortalTenant, ended_ids: set[uuid.UUID]
) -> list[uuid.UUID]:
    def newest_first(ids: set[uuid.UUID]) -> list[uuid.UUID]:
        popups = db.exec(select(Popups).where(Popups.id.in_(ids))).all()  # type: ignore[attr-defined]
        return [p.id for p in sorted(popups, key=lambda p: p.start_date, reverse=True)]

    return newest_first(set(seeded.open_ids)) + newest_first(ended_ids)


@pytest.mark.parametrize("lang", [None, "es", "fr"])
def test_items_match_the_detail_route_for_every_rung(
    client: TestClient, db: Session, seeded: PortalTenant, lang: str | None
) -> None:
    headers = _headers(seeded.human.id, lang)
    response = client.get(LIST_URL, headers=headers)
    assert response.status_code == 200, response.text
    items = response.json()

    allowed = {pid for pid, rung in seeded.ended_rungs.items() if LADDER[rung]}
    assert set(LADDER) == set(seeded.ended_rungs.values())
    assert [uuid.UUID(i["id"]) for i in items] == _expected_ids(db, seeded, allowed)

    for item in items:
        detail = client.get(f"/api/v1/popups/portal/{item['slug']}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert item == detail.json()
    if lang == "es":
        assert all(i["name"].startswith("Encuentro ") for i in items)

    # Ended popups left out of the list are the ones the detail route hides.
    for pid in set(seeded.ended_rungs) - allowed:
        slug = db.get(Popups, pid).slug
        hidden = client.get(f"/api/v1/popups/portal/{slug}", headers=headers)
        assert hidden.status_code == 404, seeded.ended_rungs[pid]


def test_access_endpoint_agrees_with_the_list(
    client: TestClient, seeded: PortalTenant
) -> None:
    headers = _headers(seeded.human.id, None)
    listed = {uuid.UUID(i["id"]) for i in client.get(LIST_URL, headers=headers).json()}
    for pid, rung in seeded.ended_rungs.items():
        access = client.get(f"/api/v1/portal/popup/{pid}/access", headers=headers)
        assert access.status_code == 200, access.text
        assert access.json()["allowed"] is LADDER[rung], rung
        assert (pid in listed) is LADDER[rung], rung


def test_other_human_sees_only_open_popups_and_their_own_ended(
    client: TestClient, db: Session, seeded: PortalTenant
) -> None:
    # The other human holds an accepted application and a ticket wherever
    # the main human's rung is "someone_elses_ticket".
    theirs = {
        pid
        for pid, rung in seeded.ended_rungs.items()
        if rung == "someone_elses_ticket"
    }
    response = client.get(LIST_URL, headers=_headers(seeded.other_human.id, None))
    assert response.status_code == 200
    ids = [uuid.UUID(i["id"]) for i in response.json()]
    assert ids == _expected_ids(db, seeded, theirs)


def test_popup_scoped_api_key_sees_only_its_popup(
    client: TestClient, db: Session, seeded: PortalTenant
) -> None:
    allowed_ended = next(
        pid for pid, rung in seeded.ended_rungs.items() if rung == "accepted"
    )
    for popup_id in (seeded.open_ids[0], allowed_ended):
        _row, raw = api_key_crud.create_for_human(
            db,
            tenant_id=seeded.tenant.id,
            human_id=seeded.human.id,
            popup_id=popup_id,
            name="list parity",
            expires_at=None,
            scopes=["events:read"],
        )
        response = client.get(LIST_URL, headers={"Authorization": f"Bearer {raw}"})
        assert response.status_code == 200, response.text
        assert [i["id"] for i in response.json()] == [str(popup_id)]
