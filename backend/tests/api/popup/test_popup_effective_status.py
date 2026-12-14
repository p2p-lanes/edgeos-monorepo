"""A popup is ended once its last day is over, without any job running.

``is_popup_ended`` (Python) and ``popup_ended_clause`` (SQL) are two forms of
one rule: stored ``ended``, or ``active`` and past ``end_date`` in the
gathering's own timezone (``has_gathering_ended``). These tests pin that the
two agree, including around midnight in timezones far from UTC, and that the
portal guards, listings and API responses follow it.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.api.event_settings.models import EventSettings
from app.api.group.models import Groups
from app.api.human.models import Humans
from app.api.popup.crud import popups_crud
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.popup.status import (
    effective_popup_status,
    is_popup_ended,
    is_popup_open,
    popup_ended_clause,
    popup_open_clause,
)
from app.api.tenant.models import Tenants
from app.core.security import create_access_token
from app.utils.calendar_date import today_in
from tests._flow_helpers import group_flow_id, seed_default_steps

READ_ONLY_DETAIL = "This popup has ended and is read-only."

LAST_DAY = date(2027, 1, 20)
BUENOS_AIRES = "America/Argentina/Buenos_Aires"  # UTC-3
TOKYO = "Asia/Tokyo"  # UTC+9
KIRITIMATI = "Pacific/Kiritimati"  # UTC+14
UTC_MINUS_12 = "Etc/GMT+12"  # UTC-12 (POSIX sign is inverted)
KATHMANDU = "Asia/Kathmandu"  # UTC+5:45
UNKNOWN_ZONE = "Mars/Olympus_Mons"  # read in UTC, like no timezone

NO_SETTINGS = object()


def _utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def _make_popup(
    db: Session,
    tenant: Tenants,
    *,
    status: str = "active",
    end_date: date | None = LAST_DAY,
    timezone: object = NO_SETTINGS,
    start_date: date | None = None,
) -> Popups:
    popup = Popups(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=f"Effective Status {uuid.uuid4().hex[:6]}",
        slug=f"effective-status-{uuid.uuid4().hex[:8]}",
        sale_type="application",
        status=status,
        currency="USD",
        start_date=start_date,
        end_date=end_date,
    )
    db.add(popup)
    db.flush()
    if timezone is not NO_SETTINGS:
        # Written directly, bypassing API validation, so an unknown zone can
        # be stored the way an old row might hold one.
        db.add(EventSettings(tenant_id=tenant.id, popup_id=popup.id, timezone=timezone))
    db.commit()
    db.refresh(popup)
    return popup


# ---------------------------------------------------------------------------
# Python helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("timezone", "now", "ended"),
    [
        # UTC: the whole of the 20th is the last day.
        (None, _utc(2027, 1, 20, 23, 59), False),
        (None, _utc(2027, 1, 21, 0, 0), True),
        # Buenos Aires: still the 20th locally while UTC is on the 21st.
        (BUENOS_AIRES, _utc(2027, 1, 21, 2, 59), False),
        (BUENOS_AIRES, _utc(2027, 1, 21, 3, 0), True),
        # Tokyo: already the 21st locally while UTC is still on the 20th.
        (TOKYO, _utc(2027, 1, 20, 14, 59), False),
        (TOKYO, _utc(2027, 1, 20, 15, 0), True),
        # Furthest zones from UTC on both sides.
        (KIRITIMATI, _utc(2027, 1, 20, 9, 59), False),
        (KIRITIMATI, _utc(2027, 1, 20, 10, 0), True),
        (UTC_MINUS_12, _utc(2027, 1, 21, 11, 59), False),
        (UTC_MINUS_12, _utc(2027, 1, 21, 12, 0), True),
        # Quarter-hour offset.
        (KATHMANDU, _utc(2027, 1, 20, 18, 14), False),
        (KATHMANDU, _utc(2027, 1, 20, 18, 15), True),
        # A zone this server does not know is read in UTC.
        (UNKNOWN_ZONE, _utc(2027, 1, 20, 23, 59), False),
        (UNKNOWN_ZONE, _utc(2027, 1, 21, 0, 0), True),
        # Long before and long after.
        (TOKYO, _utc(2027, 1, 10), False),
        (UTC_MINUS_12, _utc(2027, 2, 1), True),
    ],
)
def test_active_popup_ends_after_its_last_local_day(
    timezone: str | None, now: datetime, ended: bool
) -> None:
    popup = Popups(status=PopupStatus.active, end_date=LAST_DAY)
    assert is_popup_ended(popup, now, timezone=timezone) is ended
    assert is_popup_open(popup, now, timezone=timezone) is not ended
    expected = PopupStatus.ended if ended else PopupStatus.active
    assert effective_popup_status(popup, now, timezone=timezone) == expected


def test_popup_without_end_date_never_ends_by_date() -> None:
    popup = Popups(status=PopupStatus.active, end_date=None)
    assert not is_popup_ended(popup, _utc(2999, 1, 1), timezone=None)
    assert is_popup_open(popup, _utc(2999, 1, 1), timezone=None)


@pytest.mark.parametrize("status", [PopupStatus.draft, PopupStatus.archived])
def test_draft_and_archived_popups_never_end_by_date(status: PopupStatus) -> None:
    popup = Popups(status=status, end_date=LAST_DAY)
    now = _utc(2027, 6, 1)
    assert not is_popup_ended(popup, now, timezone=None)
    assert not is_popup_open(popup, now, timezone=None)
    assert effective_popup_status(popup, now, timezone=None) == status


def test_stored_ended_is_ended_before_its_last_day() -> None:
    # An organizer can end a gathering early.
    popup = Popups(status=PopupStatus.ended, end_date=LAST_DAY)
    assert is_popup_ended(popup, _utc(2027, 1, 1), timezone=None)
    assert not is_popup_open(popup, _utc(2027, 1, 1), timezone=None)


def test_detached_popup_is_read_in_utc() -> None:
    popup = Popups(status=PopupStatus.active, end_date=LAST_DAY)
    assert not is_popup_ended(popup, _utc(2027, 1, 20, 23, 59))
    assert is_popup_ended(popup, _utc(2027, 1, 21, 0, 0))


def test_timezone_is_looked_up_from_event_settings(
    db: Session, tenant_a: Tenants
) -> None:
    popup = _make_popup(db, tenant_a, timezone=BUENOS_AIRES)
    # 23:30 on the 20th in Buenos Aires, 02:30 on the 21st in UTC.
    assert not is_popup_ended(popup, _utc(2027, 1, 21, 2, 30))
    assert is_popup_ended(popup, _utc(2027, 1, 21, 3, 0))


# ---------------------------------------------------------------------------
# Python and SQL agree
# ---------------------------------------------------------------------------

PARITY_INSTANTS = [
    _utc(2027, 1, 19, 12, 0),
    _utc(2027, 1, 20, 0, 0),
    _utc(2027, 1, 20, 9, 59),
    _utc(2027, 1, 20, 10, 0),
    _utc(2027, 1, 20, 14, 59),
    _utc(2027, 1, 20, 15, 0),
    _utc(2027, 1, 20, 18, 14),
    _utc(2027, 1, 20, 18, 15),
    _utc(2027, 1, 20, 23, 59),
    _utc(2027, 1, 21, 0, 0),
    _utc(2027, 1, 21, 2, 59),
    _utc(2027, 1, 21, 3, 0),
    _utc(2027, 1, 21, 11, 59),
    _utc(2027, 1, 21, 12, 0),
    _utc(2027, 1, 23, 0, 0),
]


def test_python_and_sql_agree(db: Session, tenant_a: Tenants) -> None:
    popups: list[tuple[Popups, str | None]] = []
    for timezone in (
        NO_SETTINGS,
        "UTC",
        BUENOS_AIRES,
        TOKYO,
        KIRITIMATI,
        UTC_MINUS_12,
        KATHMANDU,
        UNKNOWN_ZONE,
        "",
    ):
        for status in PopupStatus:
            for end_date in (
                None,
                LAST_DAY - timedelta(days=2),
                LAST_DAY,
                LAST_DAY + timedelta(days=1),
            ):
                popup = _make_popup(
                    db, tenant_a, status=status, end_date=end_date, timezone=timezone
                )
                popups.append(
                    (popup, None if timezone is NO_SETTINGS else str(timezone))
                )
    ids = [popup.id for popup, _ in popups]

    for now in PARITY_INSTANTS:
        sql_ended = set(
            db.exec(
                select(Popups.id).where(
                    col(Popups.id).in_(ids), popup_ended_clause(now)
                )
            ).all()
        )
        sql_open = set(
            db.exec(
                select(Popups.id).where(col(Popups.id).in_(ids), popup_open_clause(now))
            ).all()
        )
        for popup, timezone in popups:
            label = (popup.status, popup.end_date, timezone, now)
            # Explicit timezone and the event-settings lookup both agree.
            assert (popup.id in sql_ended) is is_popup_ended(
                popup, now, timezone=timezone
            ), label
            assert (popup.id in sql_ended) is is_popup_ended(popup, now), label
            assert (popup.id in sql_open) is is_popup_open(popup, now), label


def test_list_active_past_end_date_uses_the_same_rule(
    db: Session, tenant_a: Tenants
) -> None:
    on_last_day = _make_popup(db, tenant_a, timezone=BUENOS_AIRES)
    past = _make_popup(db, tenant_a, timezone=TOKYO)
    stored_ended = _make_popup(db, tenant_a, status="ended", timezone=TOKYO)
    now = _utc(2027, 1, 21, 2, 0)

    due = {p.id for p in popups_crud.list_active_past_end_date(db, now)}

    assert on_last_day.id not in due
    assert past.id in due
    assert stored_ended.id not in due  # already stored as ended


# ---------------------------------------------------------------------------
# HTTP: guards, listings and responses follow the derived status
# ---------------------------------------------------------------------------


def _make_human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"effective-status-{uuid.uuid4().hex[:8]}@test.com",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_group(db: Session, tenant: Tenants, popup: Popups) -> Groups:
    group = Groups(
        sales_flow_id=group_flow_id(db, popup.id),
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"Effective Group {uuid.uuid4().hex[:6]}",
        slug=f"effective-grp-{uuid.uuid4().hex[:8]}",
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


def _auth(human: Humans) -> dict[str, str]:
    token = create_access_token(subject=human.id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


def _past_popup(
    db: Session, tenant: Tenants, *, start_date: date | None = date(2999, 1, 1)
) -> Popups:
    """Active, last day three days ago: over in every timezone.

    The far-future start date sorts it to the top of the portal list, which
    is capped at 100 rows in a shared test database.
    """
    today = datetime.now(UTC).date()
    popup = _make_popup(
        db,
        tenant,
        end_date=today - timedelta(days=3),
        timezone="UTC",
        start_date=start_date,
    )
    seed_default_steps(db, popup)
    return popup


def _on_last_day_west_of_utc(db: Session, tenant: Tenants) -> Popups:
    """Active, and today is its last day in UTC-12, where the day starts last.

    UTC is already on the next day for half of every day; the gathering is
    still on.
    """
    popup = _make_popup(
        db,
        tenant,
        end_date=today_in(UTC_MINUS_12),
        timezone=UTC_MINUS_12,
        start_date=date(2999, 1, 1),
    )
    seed_default_steps(db, popup)
    return popup


class TestGuardsWithoutTheJob:
    def test_portal_write_on_active_popup_past_its_last_day_is_rejected(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _past_popup(db, tenant_a)
        human = _make_human(db, tenant_a)

        response = client.put(
            f"/api/v1/carts/my/{popup.id}",
            headers=_auth(human),
            json={"items": {}},
        )

        assert response.status_code == 403, response.text
        assert response.json()["detail"] == READ_ONLY_DETAIL
        db.refresh(popup)
        assert popup.status == PopupStatus.active  # nothing was persisted

    def test_portal_write_on_its_last_local_day_is_allowed(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _on_last_day_west_of_utc(db, tenant_a)
        human = _make_human(db, tenant_a)

        response = client.put(
            f"/api/v1/carts/my/{popup.id}",
            headers=_auth(human),
            json={"items": {}},
        )

        assert response.status_code == 200, response.text

    def test_group_link_on_active_popup_past_its_last_day_is_gone(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _past_popup(db, tenant_a)
        group = _make_group(db, tenant_a, popup)

        response = client.get(f"/api/v1/groups/public/{group.slug}")

        assert response.status_code == 410, response.text

    def test_group_link_on_its_last_local_day_still_works(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _on_last_day_west_of_utc(db, tenant_a)
        group = _make_group(db, tenant_a, popup)

        response = client.get(f"/api/v1/groups/public/{group.slug}")

        assert response.status_code == 200, response.text


class TestListingsAndResponses:
    def test_portal_list_moves_a_past_popup_to_the_ended_group(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        past = _past_popup(db, tenant_a)
        on_last_day = _on_last_day_west_of_utc(db, tenant_a)
        human = _make_human(db, tenant_a)

        response = client.get("/api/v1/popups/portal/list", headers=_auth(human))

        assert response.status_code == 200, response.text
        listed = {p["id"]: p for p in response.json()}
        # Ended popups are only listed for participants; this human is none.
        assert str(past.id) not in listed
        assert listed[str(on_last_day.id)]["status"] == "active"
        assert listed[str(on_last_day.id)]["effective_status"] == "active"

    def test_portal_list_shows_a_past_popup_to_its_participants(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        from app.api.application.models import Applications
        from app.api.application.schemas import ApplicationStatus
        from tests._flow_helpers import application_flow_id

        past = _past_popup(db, tenant_a)
        human = _make_human(db, tenant_a)
        db.add(
            Applications(
                sales_flow_id=application_flow_id(db, past.id),
                tenant_id=tenant_a.id,
                popup_id=past.id,
                human_id=human.id,
                status=ApplicationStatus.ACCEPTED.value,
            )
        )
        db.commit()

        listed = client.get("/api/v1/popups/portal/list", headers=_auth(human))
        assert listed.status_code == 200, listed.text
        by_id = {p["id"]: p for p in listed.json()}
        assert by_id[str(past.id)]["status"] == "active"
        assert by_id[str(past.id)]["effective_status"] == "ended"

        detail = client.get(f"/api/v1/popups/portal/{past.slug}", headers=_auth(human))
        assert detail.status_code == 200, detail.text
        assert detail.json()["effective_status"] == "ended"

    def test_portal_detail_hides_a_past_popup_from_non_participants(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        past = _past_popup(db, tenant_a)
        human = _make_human(db, tenant_a)

        response = client.get(
            f"/api/v1/popups/portal/{past.slug}", headers=_auth(human)
        )

        assert response.status_code == 404, response.text

    def test_public_checkout_list_leaves_out_a_past_popup(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        past = _past_popup(db, tenant_a)
        on_last_day = _on_last_day_west_of_utc(db, tenant_a)

        response = client.get(
            "/api/v1/popups/public/list", headers={"X-Tenant-Id": str(tenant_a.id)}
        )

        assert response.status_code == 200, response.text
        ids = {p["id"] for p in response.json()}
        assert str(past.id) not in ids
        assert str(on_last_day.id) in ids

    def test_backoffice_keeps_the_stored_status_next_to_the_effective_one(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        past = _past_popup(db, tenant_a)
        headers = {"Authorization": f"Bearer {admin_token_tenant_a}"}

        response = client.get(f"/api/v1/popups/{past.id}", headers=headers)

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "active"
        assert response.json()["effective_status"] == "ended"

    def test_backoffice_update_does_not_persist_the_effective_status(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        admin_token_tenant_a: str,
    ) -> None:
        # No start date: a PATCH re-validates the date range.
        past = _past_popup(db, tenant_a, start_date=None)
        headers = {"Authorization": f"Bearer {admin_token_tenant_a}"}

        response = client.patch(
            f"/api/v1/popups/{past.id}",
            headers=headers,
            json={"tagline": "Recap"},
        )

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "active"
        assert response.json()["effective_status"] == "ended"
        db.refresh(past)
        assert past.status == PopupStatus.active
