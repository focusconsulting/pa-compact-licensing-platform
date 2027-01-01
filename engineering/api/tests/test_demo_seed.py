"""``just seed demo`` sets up every status, and the status views agree with each one."""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.status import (
    CompactEligibility,
    LicenseComputedStatus,
    PrivilegeComputedStatus,
    PrivilegeStatus,
    QualifyingLicenseStatus,
)
from licensing_api.repo.transaction import Transaction, TransactionStatus
from licensing_api.repo.user import User
from licensing_api.routes.dashboard import get_my_dashboard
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
    # A seeded checkout could never be paid, since the payment provider has never seen it.
    'transaction': set(TransactionStatus) - {TransactionStatus.INITIATED},
    'privilege': set(PrivilegeComputedStatus),
    'license': set(LicenseComputedStatus),
    'eligibility': set(ELIGIBILITY_OUTCOMES),
}


def _get_eligibility_outcome_name(is_barred: bool, eligible_again_on: date | None) -> str:
    """Return the name the seed gives to this combination of the two compact eligibility columns."""
    if is_barred:
        return 'barred' if eligible_again_on is None else 'barred_until'
    return 'not_barred' if eligible_again_on is None else 'bar_ended'


async def _fetch_actual_status(session: AsyncSession, item: ExpectedStatus) -> str:
    """Return the status the database shows for ``item``: stored for applications, requests, and transactions, computed otherwise."""
    if item.kind == 'application':
        return (await session.get_one(ParticipationApplication, item.id)).status
    if item.kind == 'privilege_request':
        return (await session.get_one(PrivilegeRequest, item.id)).status
    if item.kind == 'transaction':
        return (await session.get_one(Transaction, item.id)).status
    if item.kind == 'privilege':
        return (await session.get_one(PrivilegeStatus, item.id)).status
    if item.kind == 'license':
        return (await session.get_one(QualifyingLicenseStatus, item.id)).status
    row = await session.get_one(CompactEligibility, item.id)
    return _get_eligibility_outcome_name(row.is_barred, row.eligible_again_on)


@pytest.fixture
async def seeded_statuses(db_session) -> list[ExpectedStatus]:
    """Run the demo seed and return the status it says each seeded record has.

    The seed refuses to run twice, so these tests are skipped on a database that already holds it.
    """
    seeded_staff_user_id = await db_session.scalar(
        select(User.id).where(col(User.email) == STAFF_USERS[0][0])
    )
    if seeded_staff_user_id is not None:
        pytest.skip('this database already holds the demo seed; `just infra` resets it')
    return await seed_demo_data(db_session)


async def test_the_seed_covers_every_status_of_every_kind_of_record(seeded_statuses):
    covered = {
        kind: {item.status for item in seeded_statuses if item.kind == kind}
        for kind in _EVERY_STATUS_BY_KIND
    }

    assert covered == _EVERY_STATUS_BY_KIND


async def test_the_database_shows_each_seeded_status(db_session, seeded_statuses):
    seeded_and_actual_statuses_that_differ = [
        (item, actual_status)
        for item in seeded_statuses
        if (actual_status := await _fetch_actual_status(db_session, item)) != item.status
    ]

    assert seeded_and_actual_statuses_that_differ == []


async def test_seeding_a_second_time_raises_already_seeded(db_session, seeded_statuses):
    with pytest.raises(AlreadySeeded):
        await seed_demo_data(db_session)


# The seeded PA whose application the state has sent back for more information twice.
_PA_ASKED_TWICE_EMAIL = 'ari.asked-again@demo.example'
# The seeded PA whom Kansas found eligible.
_PA_KANSAS_FOUND_ELIGIBLE_EMAIL = 'avery.active@demo.example'


async def _fetch_user_by_email(db_session: AsyncSession, email: str) -> User:
    """Return the user with ``email``. Fails when there is not exactly one."""
    return (await db_session.scalars(select(User).where(col(User.email) == email))).one()


async def test_the_dashboard_of_the_pa_asked_twice_lists_every_step_with_both_requests(
    db_session, seeded_statuses
):
    user = await _fetch_user_by_email(db_session, _PA_ASKED_TWICE_EMAIL)

    [summary] = (await get_my_dashboard(user, db_session)).data.applications

    assert [(step.kind, step.note) for step in summary.timeline] == [
        ('applied', None),
        ('info_requested', 'Upload your NCCPA certificate.'),
        ('resubmitted', None),
        ('info_requested', 'The certificate is cut off. Upload both pages.'),
    ]


async def test_the_application_of_the_pa_asked_twice_holds_the_second_request_and_no_reply(
    db_session, seeded_statuses
):
    user = await _fetch_user_by_email(db_session, _PA_ASKED_TWICE_EMAIL)
    [summary] = (await get_my_dashboard(user, db_session)).data.applications

    application = (
        await db_session.scalars(
            select(ParticipationApplication).where(
                col(ParticipationApplication.public_id) == summary.id
            )
        )
    ).one()

    assert (application.request_note, application.response_note) == (
        'The certificate is cut off. Upload both pages.',
        None,
    )


async def test_a_pa_kansas_found_eligible_has_every_detail_verified_by_kansas_on_the_day_it_decided(
    db_session, seeded_statuses
):
    user = await _fetch_user_by_email(db_session, _PA_KANSAS_FOUND_ELIGIBLE_EMAIL)
    practitioner = (
        await db_session.scalars(select(Practitioner).where(col(Practitioner.user_id) == user.id))
    ).one()
    application = (
        await db_session.scalars(
            select(ParticipationApplication).where(
                col(ParticipationApplication.practitioner_id) == practitioner.id
            )
        )
    ).one()

    assert practitioner.model_dump(
        include={
            'identity_verified_by_state',
            'identity_verified_at',
            'residence_verified_by_state',
            'residence_verified_at',
            'contact_verified_by_state',
            'contact_verified_at',
            'education_verified_by_state',
            'education_verified_at',
            'certification_verified_by_state',
            'certification_verified_at',
        }
    ) == {
        'identity_verified_by_state': 'KS',
        'identity_verified_at': application.decided_at,
        'residence_verified_by_state': 'KS',
        'residence_verified_at': application.decided_at,
        'contact_verified_by_state': 'KS',
        'contact_verified_at': application.decided_at,
        'education_verified_by_state': 'KS',
        'education_verified_at': application.decided_at,
        'certification_verified_by_state': 'KS',
        'certification_verified_at': application.decided_at,
    }
