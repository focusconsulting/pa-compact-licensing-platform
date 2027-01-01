"""The computed status functions and views, one test per case.

Each test builds its scenario with the factories and asks the function for the
status as of an explicit date, so no test depends on today's date.
"""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from licensing_api.repo.adverse_action import AdverseAction, AdverseActionTarget
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense
from licensing_api.repo.status import (
    CompactEligibility,
    LicenseComputedStatus,
    PrivilegeComputedStatus,
    PrivilegeStatus,
)
from tests.factories import make_adverse_action, make_issued_privilege, make_practitioner

# The day on which make_issued_privilege sets the privilege, and its qualifying license, to expire.
_PRIVILEGE_AND_LICENSE_EXPIRE_ON = date(2027, 12, 31)
_DAY_AFTER_EXPIRY = date(2028, 1, 1)

_ACTION_STARTS_ON = date(2026, 7, 1)


async def _fetch_privilege_status(
    db_session: AsyncSession, privilege: Privilege, as_of: date
) -> tuple[str, str | None]:
    """Return the privilege's status on ``as_of`` and, when it is inactive, the reason."""
    result = await db_session.execute(
        text(
            'SELECT status, status_reason FROM privilege_status_on(:as_of) WHERE privilege_id = :id'
        ),
        {'as_of': as_of, 'id': privilege.id},
    )
    status, reason = result.one()
    return status, reason


async def _fetch_license_status(db_session: AsyncSession, license_id: int, as_of: date) -> str:
    """Return the qualifying license's status on ``as_of``."""
    result = await db_session.execute(
        text(
            'SELECT status FROM qualifying_license_status_on(:as_of) '
            'WHERE qualifying_license_id = :id'
        ),
        {'as_of': as_of, 'id': license_id},
    )
    return result.scalar_one()


async def _fetch_compact_eligibility(
    db_session: AsyncSession, practitioner_id: int, as_of: date
) -> tuple[bool, date | None]:
    """Return whether the practitioner is barred on ``as_of``, and the day the bar ends if it has one."""
    result = await db_session.execute(
        text(
            'SELECT is_barred, eligible_again_on FROM compact_eligibility_on(:as_of) '
            'WHERE practitioner_id = :id'
        ),
        {'as_of': as_of, 'id': practitioner_id},
    )
    is_barred, eligible_again_on = result.one()
    return is_barred, eligible_again_on


async def _deactivate_privilege(
    db_session: AsyncSession, privilege: Privilege, reason: DeactivationReason
) -> None:
    """Mark the privilege deactivated on 2026-09-01 for ``reason``."""
    privilege.administrator_status = AdministratorStatus.INACTIVE
    privilege.deactivation_reason = reason
    privilege.deactivated_at = datetime(2026, 9, 1, tzinfo=timezone.utc)
    privilege.updated_by = privilege.created_by
    await db_session.flush()


async def _make_license_adverse_action(
    db_session: AsyncSession,
    privilege: Privilege,
    *,
    effective_from: date,
    effective_until: date | None = None,
) -> AdverseAction:
    """Insert an adverse action that Kansas reported against the privilege's qualifying license.

    It is in force from ``effective_from`` through ``effective_until``, or with no end date.
    """
    return await make_adverse_action(
        db_session,
        privilege,
        against=AdverseActionTarget.QUALIFYING_LICENSE,
        privilege_id=None,
        qualifying_license_id=privilege.qualifying_license_id,
        reporting_state_code='KS',
        effective_from=effective_from,
        effective_until=effective_until,
    )


# --- privilege status ------------------------------------------------------


@pytest.mark.parametrize(
    ('as_of', 'expected'),
    [
        (date(2027, 6, 1), PrivilegeComputedStatus.ACTIVE),
        (_PRIVILEGE_AND_LICENSE_EXPIRE_ON, PrivilegeComputedStatus.ACTIVE),
        (_DAY_AFTER_EXPIRY, PrivilegeComputedStatus.EXPIRED),
    ],
    ids=['before-expiry', 'on-expiry-date', 'day-after-expiry'],
)
async def test_a_privilege_is_active_through_its_expiry_date(db_session, as_of, expected):
    privilege = await make_issued_privilege(db_session)

    assert await _fetch_privilege_status(db_session, privilege, as_of) == (expected, None)


async def test_renewing_the_license_does_not_extend_the_privilege(db_session):
    privilege = await make_issued_privilege(db_session)
    license = await db_session.get(QualifyingLicense, privilege.qualifying_license_id)
    license.expires_on = date(2029, 12, 31)
    license.updated_by = license.created_by
    await db_session.flush()

    # The license is renewed and still reported active, but under adopted Rule 3 §3.5(a) the
    # privilege keeps the expiry date the license had when the PA applied.
    assert (
        await _fetch_license_status(db_session, license.id, _DAY_AFTER_EXPIRY)
        == LicenseStatus.ACTIVE
    )
    assert await _fetch_privilege_status(db_session, privilege, _DAY_AFTER_EXPIRY) == (
        PrivilegeComputedStatus.EXPIRED,
        None,
    )


async def test_a_deactivated_privilege_is_inactive_with_its_reason_whatever_the_reason(db_session):
    statuses = {}
    for reason in DeactivationReason:
        privilege = await make_issued_privilege(db_session)
        await _deactivate_privilege(db_session, privilege, reason)
        statuses[reason] = await _fetch_privilege_status(db_session, privilege, date(2027, 6, 1))

    assert statuses == {
        reason: (PrivilegeComputedStatus.INACTIVE, reason) for reason in DeactivationReason
    }


async def test_a_deactivated_privilege_past_its_expiry_date_is_inactive_not_expired(db_session):
    privilege = await make_issued_privilege(db_session)
    await _deactivate_privilege(db_session, privilege, DeactivationReason.STATE_DEACTIVATED)

    assert await _fetch_privilege_status(db_session, privilege, _DAY_AFTER_EXPIRY) == (
        PrivilegeComputedStatus.INACTIVE,
        DeactivationReason.STATE_DEACTIVATED,
    )


@pytest.mark.parametrize(
    ('as_of', 'expected'),
    [
        (date(2026, 6, 30), PrivilegeComputedStatus.ACTIVE),
        (date(2026, 7, 1), PrivilegeComputedStatus.ENCUMBERED),
        (date(2026, 12, 31), PrivilegeComputedStatus.ENCUMBERED),
        (date(2027, 1, 1), PrivilegeComputedStatus.ACTIVE),
    ],
    ids=[
        'day-before-action-starts',
        'action-starts',
        'last-day-of-action',
        'day-after-action-ends',
    ],
)
async def test_an_action_against_the_privilege_encumbers_it_while_in_force(
    db_session, as_of, expected
):
    privilege = await make_issued_privilege(db_session)
    await make_adverse_action(
        db_session,
        privilege,
        effective_from=date(2026, 7, 1),
        effective_until=date(2026, 12, 31),
    )

    assert await _fetch_privilege_status(db_session, privilege, as_of) == (expected, None)


async def test_a_privilege_under_an_action_past_its_expiry_date_is_expired_not_encumbered(
    db_session,
):
    privilege = await make_issued_privilege(db_session)
    await make_adverse_action(db_session, privilege, effective_from=_ACTION_STARTS_ON)

    assert await _fetch_privilege_status(db_session, privilege, _DAY_AFTER_EXPIRY) == (
        PrivilegeComputedStatus.EXPIRED,
        None,
    )


async def test_an_action_against_the_license_alone_leaves_the_privilege_status_active(
    db_session,
):
    # An action against the qualifying license should end the PA's privileges. That is the job
    # of deactivate_privileges (repo/cascade.py), which marks each privilege inactive when the
    # action is reported. The status function only reads what is stored on the privilege, so on
    # its own, with no deactivation recorded, it still reports the privilege as active. This
    # test records the license action without running deactivate_privileges to show that.
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(db_session, privilege, effective_from=_ACTION_STARTS_ON)

    assert await _fetch_privilege_status(db_session, privilege, date(2026, 8, 1)) == (
        PrivilegeComputedStatus.ACTIVE,
        None,
    )


@pytest.mark.parametrize(
    ('instant', 'expected'),
    [
        # 04:30 UTC on 1 January is 23:30 on 31 December in New York (EST): still the expiry date.
        (datetime(2028, 1, 1, 4, 30, tzinfo=timezone.utc), PrivilegeComputedStatus.ACTIVE),
        (datetime(2028, 1, 1, 5, 30, tzinfo=timezone.utc), PrivilegeComputedStatus.EXPIRED),
    ],
    ids=['late-evening-in-new-york', 'after-midnight-in-new-york'],
)
async def test_a_privilege_expires_when_its_expiry_date_ends_in_the_reference_time_zone(
    db_session, instant, expected
):
    privilege = await make_issued_privilege(db_session)

    result = await db_session.execute(
        text(
            'SELECT status FROM privilege_status_on(compact_date_at(:instant)) '
            'WHERE privilege_id = :id'
        ),
        {'instant': instant, 'id': privilege.id},
    )

    assert result.scalar_one() == expected


# --- qualifying license status ---------------------------------------------


async def test_a_license_is_active_through_its_expiry_date(db_session):
    privilege = await make_issued_privilege(db_session)
    license_id = privilege.qualifying_license_id

    assert (
        await _fetch_license_status(db_session, license_id, _PRIVILEGE_AND_LICENSE_EXPIRE_ON)
        == LicenseComputedStatus.ACTIVE
    )
    assert await _fetch_license_status(db_session, license_id, _DAY_AFTER_EXPIRY) == (
        LicenseComputedStatus.EXPIRED
    )


async def test_a_license_the_state_reports_lapsed_has_the_status_lapsed(db_session):
    privilege = await make_issued_privilege(db_session)
    license = await db_session.get(QualifyingLicense, privilege.qualifying_license_id)
    license.state_reported_status = LicenseStatus.LAPSED
    license.updated_by = license.created_by
    await db_session.flush()

    assert await _fetch_license_status(db_session, license.id, date(2027, 6, 1)) == (
        LicenseComputedStatus.LAPSED
    )


@pytest.mark.parametrize(
    ('as_of', 'expected'),
    [
        (date(2026, 12, 31), LicenseComputedStatus.ACTIVE),
        (date(2027, 1, 1), LicenseComputedStatus.TERMINATED),
    ],
    ids=['day-before-termination', 'termination-date'],
)
async def test_a_voluntarily_terminated_license_is_terminated_from_that_date(
    db_session, as_of, expected
):
    privilege = await make_issued_privilege(db_session)
    license = await db_session.get(QualifyingLicense, privilege.qualifying_license_id)
    license.terminated_on = date(2027, 1, 1)
    license.updated_by = license.created_by
    await db_session.flush()

    assert await _fetch_license_status(db_session, license.id, as_of) == expected


async def test_an_action_in_force_against_the_license_encumbers_it(db_session):
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(db_session, privilege, effective_from=_ACTION_STARTS_ON)

    assert await _fetch_license_status(
        db_session, privilege.qualifying_license_id, date(2026, 8, 1)
    ) == (LicenseComputedStatus.ENCUMBERED)


# --- compact eligibility: the two-year bar (ML §4.A.8) ---------------------
# A PA whose qualifying license is restricted by an adverse action is barred from the compact
# until two years after the restriction ends.


async def test_a_practitioner_with_no_actions_is_not_barred(db_session):
    practitioner = await make_practitioner(db_session)
    assert practitioner.id is not None

    assert await _fetch_compact_eligibility(db_session, practitioner.id, date(2026, 10, 7)) == (
        False,
        None,
    )


async def test_an_action_with_no_end_date_against_the_license_bars_with_no_end_to_the_bar(
    db_session,
):
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(
        db_session, privilege, effective_from=_ACTION_STARTS_ON, effective_until=None
    )

    assert await _fetch_compact_eligibility(
        db_session, privilege.practitioner_id, date(2026, 8, 1)
    ) == (
        True,
        None,
    )


@pytest.mark.parametrize(
    ('as_of', 'is_barred'),
    [
        (date(2026, 12, 31), True),  # the last restricted day
        (date(2028, 12, 31), True),  # the day before two years have elapsed
        (date(2029, 1, 1), False),  # two years from the first unrestricted day, 1 January 2027
    ],
    ids=['last-restricted-day', 'day-before-bar-ends', 'bar-ends'],
)
async def test_the_bar_lasts_two_years_from_the_first_unrestricted_day(
    db_session, as_of, is_barred
):
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(
        db_session, privilege, effective_from=_ACTION_STARTS_ON, effective_until=date(2026, 12, 31)
    )

    assert await _fetch_compact_eligibility(db_session, privilege.practitioner_id, as_of) == (
        is_barred,
        date(2029, 1, 1),
    )


async def test_the_bar_from_a_leap_day_ends_on_the_last_day_of_february(db_session):
    # Restricted through 28 February 2028, so unrestricted from 29 February 2028.
    # Postgres adds two years to 29 February as 28 February 2030.
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(
        db_session, privilege, effective_from=_ACTION_STARTS_ON, effective_until=date(2028, 2, 28)
    )

    assert await _fetch_compact_eligibility(
        db_session, privilege.practitioner_id, date(2030, 3, 1)
    ) == (
        False,
        date(2030, 2, 28),
    )


async def test_with_two_actions_the_bar_runs_from_the_one_that_ends_later(db_session):
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(
        db_session, privilege, effective_from=_ACTION_STARTS_ON, effective_until=date(2026, 12, 31)
    )
    await _make_license_adverse_action(
        db_session, privilege, effective_from=_ACTION_STARTS_ON, effective_until=date(2027, 6, 30)
    )

    assert await _fetch_compact_eligibility(
        db_session, privilege.practitioner_id, date(2027, 7, 1)
    ) == (
        True,
        date(2029, 7, 1),
    )


async def test_an_action_that_has_not_started_does_not_bar(db_session):
    privilege = await make_issued_privilege(db_session)
    await _make_license_adverse_action(db_session, privilege, effective_from=date(2026, 7, 1))

    assert await _fetch_compact_eligibility(
        db_session, privilege.practitioner_id, date(2026, 6, 30)
    ) == (
        False,
        None,
    )


async def test_an_action_against_a_privilege_does_not_bar(db_session):
    # Lifting an action against a privilege restores that privilege, so only
    # actions against the qualifying license start the bar.
    privilege = await make_issued_privilege(db_session)
    await make_adverse_action(db_session, privilege, effective_from=_ACTION_STARTS_ON)

    assert await _fetch_compact_eligibility(
        db_session, privilege.practitioner_id, date(2026, 8, 1)
    ) == (
        False,
        None,
    )


# --- views -----------------------------------------------------------------


async def test_each_status_view_reports_the_status_as_of_today(db_session):
    # Each view calls its status function with today's date. The privilege and the license
    # expire in 2099, so the result is the same whenever the test runs.
    privilege = await make_issued_privilege(db_session, expires_on=date(2099, 12, 31))
    license = await db_session.get_one(QualifyingLicense, privilege.qualifying_license_id)
    license.expires_on = date(2099, 12, 31)
    license.updated_by = license.created_by
    await db_session.flush()

    status = await db_session.get(PrivilegeStatus, privilege.id)
    license_status = await db_session.execute(
        text('SELECT status FROM v_qualifying_license_status WHERE qualifying_license_id = :id'),
        {'id': privilege.qualifying_license_id},
    )
    eligibility = await db_session.execute(
        select(CompactEligibility).where(
            col(CompactEligibility.practitioner_id) == privilege.practitioner_id
        )
    )

    assert status is not None
    assert (
        status.status,
        license_status.scalar_one(),
        eligibility.scalar_one().is_barred,
    ) == (PrivilegeComputedStatus.ACTIVE, LicenseComputedStatus.ACTIVE, False)
