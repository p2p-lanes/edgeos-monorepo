"""A gathering's end date is inclusive: it ends once its last day is over."""

from datetime import UTC, date, datetime, timedelta, timezone

from app.utils.calendar_date import end_of_day_utc, has_gathering_ended, today_utc

LAST_DAY = date(2027, 1, 20)


def test_gathering_is_not_ended_on_its_last_day() -> None:
    for hour in (0, 12, 23):
        now = datetime(2027, 1, 20, hour, 59, tzinfo=UTC)
        assert not has_gathering_ended(LAST_DAY, now)


def test_gathering_is_ended_the_day_after_its_last_day() -> None:
    now = datetime(2027, 1, 21, 0, 0, tzinfo=UTC)
    assert has_gathering_ended(LAST_DAY, now)


def test_gathering_whose_end_date_was_yesterday_is_ended() -> None:
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    assert has_gathering_ended(yesterday)
    assert not has_gathering_ended(datetime.now(UTC).date())


def test_gathering_without_end_date_never_ends_by_date() -> None:
    assert not has_gathering_ended(None, datetime(2099, 1, 1, tzinfo=UTC))


def test_today_is_the_utc_day() -> None:
    # 22:00 on the 20th at UTC-5 is already the 21st in UTC.
    now = datetime(2027, 1, 20, 22, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert today_utc(now) == date(2027, 1, 21)
    assert has_gathering_ended(LAST_DAY, now)
    # A naive datetime is read as UTC.
    assert today_utc(datetime(2027, 1, 20, 23, 59)) == LAST_DAY


def test_end_of_day_utc_is_the_next_midnight() -> None:
    assert end_of_day_utc(LAST_DAY) == datetime(2027, 1, 21, tzinfo=UTC)
