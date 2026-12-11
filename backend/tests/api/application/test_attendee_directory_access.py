"""Only participants of a popup may read its attendee directory.

Any portal token carries ``portal:directory:read`` and anyone can create a
portal human with an email, so the directory endpoints must also check that
the caller holds an active ticket or an accepted application in that popup.
"""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.application.directory_access import DIRECTORY_ACCESS_DENIED_DETAIL
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.human.models import Humans
from app.api.tenant.models import Tenants
from app.core.config import settings
from app.core.security import create_access_token
from tests.api.application.test_attendee_directory import (
    _application,
    _attendee,
    _category,
    _human,
    _popup,
    _product,
)


def _headers(human_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(subject=human_id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(db: Session, tenant_a: Tenants):
    """An open directory with one listed attendee, plus a second popup."""
    popup = _popup(db, tenant_a)
    popup.show_attendee_directory = True
    db.add(popup)
    db.commit()
    main = _category(db, popup, "main", is_primary=True)
    product = _product(db, popup, name="GA")

    listed = _human(db, tenant_a, "Listed", "Person")
    _attendee(
        db,
        popup,
        _application(db, popup, listed),
        listed,
        main,
        tickets=1,
        product=product,
    )

    other_popup = _popup(db, tenant_a)
    other_popup.show_attendee_directory = True
    db.add(other_popup)
    db.commit()

    return {
        "tenant": tenant_a,
        "popup": popup,
        "main": main,
        "product": product,
        "other_popup": other_popup,
    }


def _urls(popup_id: uuid.UUID) -> list[str]:
    return [
        f"/api/v1/applications/my/directory/{popup_id}",
        f"/api/v1/applications/my/directory/{popup_id}/csv",
        f"/api/v1/humans/portal/search?popup_id={popup_id}",
    ]


def _assert_denied(client: TestClient, human: Humans, popup_id: uuid.UUID) -> None:
    for url in _urls(popup_id):
        response = client.get(url, headers=_headers(human.id))
        assert response.status_code == 403, (url, response.text)
        assert response.json()["detail"] == DIRECTORY_ACCESS_DENIED_DETAIL
        assert "Listed" not in response.text


def _assert_allowed(
    client: TestClient,
    human: Humans,
    popup_id: uuid.UUID,
    *,
    expected_name: str = "Listed",
) -> None:
    for url in _urls(popup_id):
        response = client.get(url, headers=_headers(human.id))
        assert response.status_code == 200, (url, response.text)
        assert expected_name in response.text, url


def test_human_without_ticket_or_application_is_denied(
    db: Session, client: TestClient, world
) -> None:
    stranger = _human(db, world["tenant"], "Throwaway", "Mailbox")

    _assert_denied(client, stranger, world["popup"].id)


def test_ticket_holder_is_allowed(db: Session, client: TestClient, world) -> None:
    popup = world["popup"]
    holder = _human(db, world["tenant"], "Holder", "Ticket")
    _attendee(
        db,
        popup,
        _application(db, popup, holder, status=ApplicationStatus.IN_REVIEW.value),
        holder,
        world["main"],
        tickets=1,
        product=world["product"],
    )

    _assert_allowed(client, holder, popup.id)


def test_ticket_grants_access_without_an_application(
    db: Session, client: TestClient, world
) -> None:
    popup = world["popup"]
    holder = _human(db, world["tenant"], "Granted", "Ticket")
    attendee = Attendees(
        id=uuid.uuid4(),
        tenant_id=popup.tenant_id,
        application_id=None,
        popup_id=popup.id,
        human_id=holder.id,
        name="Granted Ticket",
        category_id=world["main"].id,
        email=holder.email,
    )
    db.add(attendee)
    db.add(
        AttendeeProducts(
            id=uuid.uuid4(),
            tenant_id=popup.tenant_id,
            attendee_id=attendee.id,
            product_id=world["product"].id,
            product_category_snapshot="ticket",
            check_in_code=uuid.uuid4().hex[:10].upper(),
        )
    )
    db.commit()

    _assert_allowed(client, holder, popup.id)


def test_accepted_application_without_ticket_is_allowed(
    db: Session, client: TestClient, world
) -> None:
    popup = world["popup"]
    applicant = _human(db, world["tenant"], "Accepted", "Applicant")
    _application(db, popup, applicant)

    _assert_allowed(client, applicant, popup.id)


@pytest.mark.parametrize(
    "app_status",
    [
        ApplicationStatus.DRAFT.value,
        ApplicationStatus.IN_REVIEW.value,
        ApplicationStatus.REJECTED.value,
        ApplicationStatus.WITHDRAWN.value,
    ],
)
def test_non_accepted_application_without_ticket_is_denied(
    db: Session, client: TestClient, world, app_status: str
) -> None:
    popup = world["popup"]
    applicant = _human(db, world["tenant"], "Pending", "Applicant")
    _application(db, popup, applicant, status=app_status)

    _assert_denied(client, applicant, popup.id)


def test_revoked_ticket_is_not_enough(db: Session, client: TestClient, world) -> None:
    popup = world["popup"]
    revoked = _human(db, world["tenant"], "Revoked", "Ticket")
    attendee = _attendee(
        db,
        popup,
        _application(db, popup, revoked, status=ApplicationStatus.IN_REVIEW.value),
        revoked,
        world["main"],
        tickets=1,
        product=world["product"],
    )
    for ticket in db.exec(
        select(AttendeeProducts).where(AttendeeProducts.attendee_id == attendee.id)
    ).all():
        ticket.revoked_at = datetime.now(UTC)
        db.add(ticket)
    db.commit()

    _assert_denied(client, revoked, popup.id)


def test_ticket_or_application_in_another_popup_is_not_enough(
    db: Session, client: TestClient, world
) -> None:
    other = world["other_popup"]
    other_main = _category(db, other, "main", is_primary=True)
    elsewhere = _human(db, world["tenant"], "Other", "Popup")
    _attendee(
        db,
        other,
        _application(db, other, elsewhere),
        elsewhere,
        other_main,
        tickets=1,
        product=_product(db, other),
    )

    _assert_allowed(client, elsewhere, other.id, expected_name="Other")
    _assert_denied(client, elsewhere, world["popup"].id)


@pytest.mark.usefixtures("cache_enabled")
def test_cached_page_is_not_served_to_a_non_participant(
    db: Session, client: TestClient, world
) -> None:
    popup = world["popup"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    participant = _human(db, world["tenant"], "Warm", "Cache")
    _application(db, popup, participant)
    assert client.get(url, headers=_headers(participant.id)).status_code == 200

    stranger = _human(db, world["tenant"], "Cold", "Visitor")
    response = client.get(url, headers=_headers(stranger.id))

    assert response.status_code == 403
    assert "results" not in response.json()


def test_disabled_directory_still_answers_404_before_eligibility(
    db: Session, client: TestClient, world
) -> None:
    popup = world["popup"]
    popup.show_attendee_directory = False
    db.add(popup)
    db.commit()
    stranger = _human(db, world["tenant"], "Nobody", "Here")

    response = client.get(
        f"/api/v1/applications/my/directory/{popup.id}",
        headers=_headers(stranger.id),
    )

    assert response.status_code == 404


@pytest.fixture
def cache_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DIRECTORY_CACHE_TTL_SECONDS", 30)
