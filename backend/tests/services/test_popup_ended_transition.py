"""Tests for the automatic active -> ended popup transition job."""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlmodel import Session

from app.api.event_settings.models import EventSettings
from app.api.popup.crud import popups_crud
from app.api.popup.models import Popups
from app.api.popup.schemas import PopupStatus
from app.api.tenant.models import Tenants
from app.services.popup_ended_transition import transition_ended_popups


def _make_popup(
    db: Session,
    tenant: Tenants,
    *,
    end_date: date | None,
    status: str = "active",
    slug_prefix: str = "recap",
    timezone: str | None = None,
) -> Popups:
    popup = Popups(
        tenant_id=tenant.id,
        name="Recap Test Popup",
        slug=f"{slug_prefix}-{uuid.uuid4().hex[:6]}",
        sale_type="application",
        status=status,
        currency="USD",
        end_date=end_date,
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    if timezone is not None:
        db.add(EventSettings(tenant_id=tenant.id, popup_id=popup.id, timezone=timezone))
        db.commit()
    return popup


def _fresh_status(db: Session, popup_id: uuid.UUID) -> str:
    db.expire_all()
    p = db.get(Popups, popup_id)
    assert p is not None
    return str(p.status)


def test_active_popup_past_end_date_becomes_ended(
    db: Session, tenant_a: Tenants
) -> None:
    past = datetime.now(UTC).date() - timedelta(days=1)
    popup = _make_popup(db, tenant_a, end_date=past, slug_prefix="past")

    summary = transition_ended_popups(db)

    assert _fresh_status(db, popup.id) == PopupStatus.ended
    assert summary["transitioned"] >= 1
    assert summary["failures"] == 0


def test_active_popup_on_its_last_day_untouched(db: Session, tenant_a: Tenants) -> None:
    # end_date is inclusive: a gathering whose last day is today is still on.
    today = datetime.now(UTC).date()
    popup = _make_popup(db, tenant_a, end_date=today, slug_prefix="lastday")

    transition_ended_popups(db)

    assert _fresh_status(db, popup.id) == PopupStatus.active


def test_active_popup_future_end_date_untouched(db: Session, tenant_a: Tenants) -> None:
    future = datetime.now(UTC).date() + timedelta(days=5)
    popup = _make_popup(db, tenant_a, end_date=future, slug_prefix="future")

    transition_ended_popups(db)

    assert _fresh_status(db, popup.id) == PopupStatus.active


def test_active_popup_without_end_date_untouched(
    db: Session, tenant_a: Tenants
) -> None:
    popup = _make_popup(db, tenant_a, end_date=None, slug_prefix="noend")

    transition_ended_popups(db)

    assert _fresh_status(db, popup.id) == PopupStatus.active


def test_already_ended_popup_not_reprocessed(db: Session, tenant_a: Tenants) -> None:
    past = datetime.now(UTC).date() - timedelta(days=1)
    popup = _make_popup(
        db, tenant_a, end_date=past, status="ended", slug_prefix="already"
    )

    summary = transition_ended_popups(db)

    assert _fresh_status(db, popup.id) == PopupStatus.ended
    # The already-ended popup must not be counted as a new transition.
    # (Other tests in this module may add their own; assert this one is stable.)
    assert summary["failures"] == 0


def _due_ids(db: Session, now: datetime) -> set[uuid.UUID]:
    return {p.id for p in popups_crud.list_active_past_end_date(db, now)}


def test_end_date_is_read_in_a_negative_offset_timezone(
    db: Session, tenant_a: Tenants
) -> None:
    last_day = date(2027, 1, 20)
    local = _make_popup(
        db,
        tenant_a,
        end_date=last_day,
        slug_prefix="ba",
        timezone="America/Argentina/Buenos_Aires",
    )
    no_tz = _make_popup(db, tenant_a, end_date=last_day, slug_prefix="notz")

    # 23:00 on the 20th in Buenos Aires; UTC has already rolled over.
    due = _due_ids(db, datetime(2027, 1, 21, 2, 0, tzinfo=UTC))
    assert local.id not in due
    assert no_tz.id in due  # no timezone: read in UTC

    # 00:00 on the 21st in Buenos Aires.
    assert local.id in _due_ids(db, datetime(2027, 1, 21, 3, 0, tzinfo=UTC))


def test_end_date_is_read_in_a_positive_offset_timezone(
    db: Session, tenant_a: Tenants
) -> None:
    last_day = date(2027, 1, 20)
    local = _make_popup(
        db, tenant_a, end_date=last_day, slug_prefix="tokyo", timezone="Asia/Tokyo"
    )
    no_tz = _make_popup(db, tenant_a, end_date=last_day, slug_prefix="notz")

    # 23:00 on the 20th in Tokyo.
    assert local.id not in _due_ids(db, datetime(2027, 1, 20, 14, 0, tzinfo=UTC))

    # 01:00 on the 21st in Tokyo, still the 20th in UTC.
    due = _due_ids(db, datetime(2027, 1, 20, 16, 0, tzinfo=UTC))
    assert local.id in due
    assert no_tz.id not in due
