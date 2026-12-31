"""Day arithmetic boundaries (Principle XIII, ADR-0006, ADR-0011)."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from licensing_api import days

NEW_YORK = ZoneInfo('America/New_York')


async def test_the_reference_time_zone_is_the_one_in_compact_settings(db_session):
    # A newly migrated database has America/New_York in compact_settings.
    assert await days.get_reference_time_zone(db_session) == NEW_YORK


async def test_compact_today_is_the_date_of_the_database_clock_in_the_reference_zone(db_session):
    database_now = (await db_session.scalars(select(func.now()))).one()

    assert await days.get_compact_today(db_session) == days.compact_date_at(database_now, NEW_YORK)


@pytest.mark.parametrize(
    ('instant', 'expected_date'),
    [
        # 23:30 on 31 October, Eastern daylight time, is already 1 November in UTC.
        (datetime(2026, 11, 1, 3, 30, tzinfo=timezone.utc), date(2026, 10, 31)),
        # Daylight saving ends at 02:00 on 1 November 2026: the day is 25 hours long.
        (datetime(2026, 11, 1, 4, 30, tzinfo=timezone.utc), date(2026, 11, 1)),
        (datetime(2026, 11, 2, 4, 30, tzinfo=timezone.utc), date(2026, 11, 1)),
        (datetime(2026, 11, 2, 5, 0, tzinfo=timezone.utc), date(2026, 11, 2)),
        # Daylight saving starts at 02:00 on 8 March 2026: the day is 23 hours long.
        (datetime(2026, 3, 9, 3, 59, tzinfo=timezone.utc), date(2026, 3, 8)),
        (datetime(2026, 3, 9, 4, 0, tzinfo=timezone.utc), date(2026, 3, 9)),
    ],
    ids=[
        'late_evening_in_daylight_time',
        'start_of_the_25_hour_day',
        'end_of_the_25_hour_day',
        'midnight_after_the_25_hour_day',
        'end_of_the_23_hour_day',
        'midnight_after_the_23_hour_day',
    ],
)
def test_an_instant_falls_on_its_day_in_the_reference_zone(instant, expected_date):
    assert days.compact_date_at(instant, NEW_YORK) == expected_date


def test_a_datetime_without_a_time_zone_raises_value_error():
    with pytest.raises(ValueError, match='naive'):
        days.compact_date_at(datetime(2026, 11, 1, 12), NEW_YORK)


@pytest.mark.parametrize(
    ('start', 'days_to_add', 'expected_date'),
    [
        (date(2026, 12, 31), 1, date(2027, 1, 1)),
        (date(2026, 3, 1), -1, date(2026, 2, 28)),
        # 2028 is a leap year.
        (date(2028, 3, 1), -1, date(2028, 2, 29)),
    ],
    ids=['into_the_next_year', 'back_into_february', 'back_onto_a_leap_day'],
)
def test_add_days_crosses_year_month_and_leap_day_boundaries(start, days_to_add, expected_date):
    assert days.add_days(start, days_to_add) == expected_date


@pytest.mark.parametrize(
    ('end', 'expected_days'),
    [(date(2026, 10, 21), 0), (date(2026, 12, 20), 60), (date(2026, 10, 20), -1)],
    ids=['the_same_day', 'sixty_days_later', 'the_day_before'],
)
def test_days_between_counts_calendar_days_from_start_to_end_and_is_negative_going_backwards(
    end, expected_days
):
    assert days.days_between(date(2026, 10, 21), end) == expected_days


def test_federal_holidays_returns_the_eleven_holidays_of_2026_on_the_days_they_are_observed():
    assert days.federal_holidays(2026) == {
        date(2026, 1, 1),
        date(2026, 1, 19),
        date(2026, 2, 16),
        date(2026, 5, 25),
        date(2026, 6, 19),
        # Independence Day falls on a Saturday.
        date(2026, 7, 3),
        date(2026, 9, 7),
        date(2026, 10, 12),
        date(2026, 11, 11),
        date(2026, 11, 26),
        date(2026, 12, 25),
    }


def test_a_saturday_new_years_day_is_observed_on_the_friday_of_the_year_before():
    # 1 January 2028 is a Saturday.
    assert date(2027, 12, 31) in days.federal_holidays(2027)
    assert date(2028, 1, 1) not in days.federal_holidays(2028)
    assert date(2027, 12, 31) not in days.federal_holidays(2028)


def test_a_sunday_holiday_is_observed_on_monday():
    # 4 July 2027 is a Sunday.
    holidays = days.federal_holidays(2027)
    assert date(2027, 7, 5) in holidays
    assert date(2027, 7, 4) not in holidays


def test_a_saturday_holiday_is_observed_on_friday():
    # Christmas 2027 is a Saturday.
    holidays = days.federal_holidays(2027)
    assert date(2027, 12, 24) in holidays
    assert date(2027, 12, 25) not in holidays


@pytest.mark.parametrize(
    ('day', 'is_business_day'),
    [
        (date(2026, 10, 21), True),
        (date(2026, 10, 24), False),
        (date(2026, 10, 25), False),
        (date(2026, 7, 3), False),
        (date(2026, 11, 26), False),
    ],
    ids=['wednesday', 'saturday', 'sunday', 'observed_independence_day', 'thanksgiving'],
)
def test_only_a_weekday_that_is_not_a_federal_holiday_is_a_business_day(day, is_business_day):
    assert days.is_business_day(day) is is_business_day


@pytest.mark.parametrize(
    ('start', 'business_days_to_add', 'expected_date'),
    [
        # Rule 4 §4.4(b)(2): five business days after an order on a Monday.
        (date(2026, 10, 19), 5, date(2026, 10, 26)),
        # One business day after a Friday is Monday.
        (date(2026, 10, 16), 1, date(2026, 10, 19)),
        # An order on a Saturday: the count starts on Monday.
        (date(2026, 10, 17), 5, date(2026, 10, 23)),
        # Across the observed Independence Day and the weekend after it.
        (date(2026, 7, 2), 1, date(2026, 7, 6)),
        # Across Thanksgiving.
        (date(2026, 11, 25), 1, date(2026, 11, 27)),
        # Across Christmas and New Year's Day.
        (date(2026, 12, 24), 2, date(2026, 12, 29)),
        (date(2026, 12, 31), 1, date(2027, 1, 4)),
    ],
    ids=[
        'five_days_from_a_monday',
        'one_day_from_a_friday',
        'five_days_from_a_saturday',
        'across_independence_day',
        'across_thanksgiving',
        'across_christmas',
        'across_new_years_day',
    ],
)
def test_add_business_days_skips_weekends_and_federal_holidays(
    start, business_days_to_add, expected_date
):
    assert days.add_business_days(start, business_days_to_add) == expected_date


def test_add_business_days_with_a_negative_count_goes_back_to_an_earlier_business_day():
    # One business day before Monday 19 October 2026 is the Friday.
    assert days.add_business_days(date(2026, 10, 19), -1) == date(2026, 10, 16)


def test_add_business_days_of_zero_returns_the_start_even_on_a_weekend():
    # 17 October 2026 is a Saturday.
    assert days.add_business_days(date(2026, 10, 17), 0) == date(2026, 10, 17)
