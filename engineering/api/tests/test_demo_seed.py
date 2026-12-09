"""``just seed demo`` sets up every status, and the status views agree with each one."""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.status import (
    CompactEligibility,
    LicenseComputedStatus,
    PrivilegeComputedStatus,
    PrivilegeStatus,
    QualifyingLicenseStatus,
)
from licensing_api.repo.user import User
from seed.demo import (
    ELIGIBILITY_OUTCOMES,
    STAFF_USERS,
    AlreadySeeded,
    ExpectedStatus,
    seed_demo_data,
)

_EVERY_STATUS_BY_KIND = {
    'application': set(ApplicationStatus),
    'privilege_request': set(PrivilegeRequestStatus),
    'privilege': set(PrivilegeComputedStatus),
    'license': set(LicenseComputedStatus),
    'eligibility': set(ELIGIBILITY_OUTCOMES),
}


def _eligibility_outcome(is_barred: bool, eligible_again_on: date | None) -> str:
    """Return the name the seed gives to this combination of the two compact eligibility columns."""
    if is_barred:
        return 'barred' if eligible_again_on is None else 'barred_until'
    return 'not_barred' if eligible_again_on is None else 'bar_ended'


async def _fetch_actual_status(session: AsyncSession, item: ExpectedStatus) -> str:
    """Return the status the database shows for ``item``: stored for applications and requests, computed otherwise."""
    if item.kind == 'application':
        return (await session.get_one(ParticipationApplication, item.id)).status
    if item.kind == 'privilege_request':
        return (await session.get_one(PrivilegeRequest, item.id)).status
    if item.kind == 'privilege':
        return (await session.get_one(PrivilegeStatus, item.id)).status
    if item.kind == 'license':
        return (await session.get_one(QualifyingLicenseStatus, item.id)).status
    row = await session.get_one(CompactEligibility, item.id)
    return _eligibility_outcome(row.is_barred, row.eligible_again_on)


@pytest.fixture
async def seeded_statuses(db_session) -> list[ExpectedStatus]:
    """Run the demo seed and return the status it says each seeded record has.

    The seed refuses to run twice, so these tests are skipped on a database that already holds it.
    """
    already = await db_session.scalar(select(User.id).where(col(User.email) == STAFF_USERS[0][0]))
    if already is not None:
        pytest.skip('this database already holds the demo seed; `just infra` resets it')
    return await seed_demo_data(db_session)


async def test_the_seed_covers_every_status_of_every_kind_of_record(seeded_statuses):
    covered = {
        kind: {item.status for item in seeded_statuses if item.kind == kind}
        for kind in _EVERY_STATUS_BY_KIND
    }

    assert covered == _EVERY_STATUS_BY_KIND


async def test_the_database_shows_each_seeded_status(db_session, seeded_statuses):
    wrong = [
        (item, actual)
        for item in seeded_statuses
        if (actual := await _fetch_actual_status(db_session, item)) != item.status
    ]

    assert wrong == []


async def test_seeding_a_second_time_raises_already_seeded(db_session, seeded_statuses):
    with pytest.raises(AlreadySeeded):
        await seed_demo_data(db_session)
