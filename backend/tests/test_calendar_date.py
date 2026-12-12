"""A gathering's end date is inclusive in its own timezone: it ends once its
last local day is over. Without a timezone its days are read in UTC."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app.utils.calendar_date import (
    end_of_day,
    gathering_timezone_name,
    has_gathering_ended,
    has_gathering_started,
    start_of_day,
    today_in,
)

LAST_DAY = date(2027, 1, 20)
BUENOS_AIRES = "America/Argentina/Buenos_Aires"  # UTC-3
TOKYO = "Asia/Tokyo"  # UTC+9


def _utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize("tz", [None, "UTC", BUENOS_AIRES, TOKYO])
def test_gathering_is_not_ended_at_any_time_on_its_last_local_day(
    tz: str | None,
) -> None:
    zone = start_of_day(LAST_DAY, tz).tzinfo
    for hour, minute in ((0, 0), (12, 0), (23, 59)):
        now = datetime(2027, 1, 20, hour, minute, tzinfo=zone)
        assert not has_gathering_ended(LAST_DAY, now, tz)


@pytest.mark.parametrize("tz", [None, "UTC", BUENOS_AIRES, TOKYO])
def test_gathering_is_ended_from_the_next_local_day(tz: str | None) -> None:
    assert has_gathering_ended(LAST_DAY, end_of_day(LAST_DAY, tz), tz)


def test_negative_offset_is_not_ended_when_utc_has_rolled_over() -> None:
    # 23:00 on the 20th in Buenos Aires is 02:00 on the 21st in UTC.
    now = _utc(2027, 1, 21, 2, 0)
    assert not has_gathering_ended(LAST_DAY, now, BUENOS_AIRES)
    assert has_gathering_ended(LAST_DAY, now, None)
    assert has_gathering_ended(LAST_DAY, _utc(2027, 1, 21, 3, 0), BUENOS_AIRES)


def test_positive_offset_is_ended_before_utc_rolls_over() -> None:
    # 23:00 on the 20th in Tokyo is 14:00 on the 20th in UTC.
    assert not has_gathering_ended(LAST_DAY, _utc(2027, 1, 20, 14, 0), TOKYO)
    # 01:00 on the 21st in Tokyo is still the 20th in UTC.
    now = _utc(2027, 1, 20, 16, 0)
    assert has_gathering_ended(LAST_DAY, now, TOKYO)
    assert not has_gathering_ended(LAST_DAY, now, None)


def test_gathering_whose_end_date_was_yesterday_is_ended() -> None:
    for tz in (None, BUENOS_AIRES, TOKYO):
        today = today_in(tz)
        assert has_gathering_ended(today - timedelta(days=1), timezone=tz)
        assert not has_gathering_ended(today, timezone=tz)


def test_gathering_without_end_date_never_ends_by_date() -> None:
    assert not has_gathering_ended(None, _utc(2099, 1, 1), TOKYO)


def test_has_started_from_the_start_of_its_first_local_day() -> None:
    first = date(2027, 1, 10)
    # 23:30 on the 9th in Buenos Aires is 02:30 on the 10th in UTC.
    now = _utc(2027, 1, 10, 2, 30)
    assert not has_gathering_started(first, now, BUENOS_AIRES)
    assert has_gathering_started(first, now, None)
    assert has_gathering_started(first, _utc(2027, 1, 9, 15, 0), TOKYO)
    assert not has_gathering_started(None, now)


def test_missing_or_unknown_timezone_falls_back_to_utc() -> None:
    assert gathering_timezone_name(None) == "UTC"
    assert gathering_timezone_name("") == "UTC"
    assert gathering_timezone_name("Not/AZone") == "UTC"
    assert gathering_timezone_name(TOKYO) == TOKYO
    # A naive ``now`` is read as UTC.
    assert today_in(None, datetime(2027, 1, 20, 23, 59)) == LAST_DAY
    offset = datetime(2027, 1, 20, 22, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert today_in(None, offset) == date(2027, 1, 21)


def test_day_bounds_are_local_midnights() -> None:
    assert start_of_day(LAST_DAY, TOKYO) == _utc(2027, 1, 19, 15, 0)
    assert end_of_day(LAST_DAY, BUENOS_AIRES) == _utc(2027, 1, 21, 3, 0)
    assert end_of_day(LAST_DAY, None) == _utc(2027, 1, 21)
