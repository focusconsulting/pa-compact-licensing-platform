"""The relationship predicates: which PAs a state may see (ADR-0021)."""

from datetime import date, datetime, timezone

import pytest
from sqlmodel import col, select

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.scope import (
    has_applied_through,
    has_submitted_privilege_request_to,
    holds_license_in,
    related_to,
)
from tests.factories import (
    make_application,
    make_eligible_application,
    make_practitioner,
    make_qualifying_license,
    make_submitted_request,
)


async def _matching(session, condition, *candidates: Practitioner) -> set[int | None]:
    rows = await session.scalars(
        select(Practitioner.id).where(
            condition, col(Practitioner.id).in_([p.id for p in candidates])
        )
    )
    return set(rows.all())


AT = datetime(2026, 6, 1, tzinfo=timezone.utc)
PA = col(Practitioner.id)


@pytest.mark.parametrize(
    ('status', 'fields', 'related'),
    [
        (ApplicationStatus.DRAFT, {}, False),
        (ApplicationStatus.SUBMITTED, {'opened_at': AT}, True),
        (ApplicationStatus.WITHDRAWN, {'opened_at': AT, 'withdrawn_at': AT}, True),
    ],
)
async def test_a_state_is_the_sql_once_an_application_leaves_draft(
    db_session, status, fields, related
):
    practitioner = await make_practitioner(db_session)
    await make_application(db_session, practitioner, sql_state_code='NE', status=status, **fields)

    assert await _matching(db_session, has_applied_through('ne', PA), practitioner) == (
        {practitioner.id} if related else set()
    )
    assert await _matching(db_session, has_applied_through('KS', PA), practitioner) == set()


async def test_a_state_is_remote_once_the_request_is_paid_and_after_it_is_withdrawn(db_session):
    unpaid, paid, withdrawn, abandoned = [await make_practitioner(db_session) for _ in range(4)]
    unpaid_fields = {'submitted_at': None, 'ql_expires_on_snapshot': None}
    for practitioner, fields in [
        (unpaid, {'status': PrivilegeRequestStatus.PENDING_PAYMENT, **unpaid_fields}),
        (paid, {}),
        (withdrawn, {'status': PrivilegeRequestStatus.WITHDRAWN, 'withdrawn_at': AT}),
        (
            abandoned,
            {'status': PrivilegeRequestStatus.WITHDRAWN, 'withdrawn_at': AT, **unpaid_fields},
        ),
    ]:
        application = await make_eligible_application(db_session, practitioner)
        await make_submitted_request(db_session, application, **fields)

    candidates = (unpaid, paid, withdrawn, abandoned)
    assert await _matching(
        db_session, has_submitted_privilege_request_to('ok', PA), *candidates
    ) == {
        paid.id,
        withdrawn.id,
    }
    assert (
        await _matching(db_session, has_submitted_privilege_request_to('MO', PA), *candidates)
        == set()
    )


async def test_a_state_holding_a_license_is_related_whatever_its_status(db_session):
    active, expired, other = [await make_practitioner(db_session) for _ in range(3)]
    await make_qualifying_license(db_session, active, state_code='MO')
    await make_qualifying_license(
        db_session, expired, state_code='MO', state_reported_status='expired'
    )
    await make_qualifying_license(db_session, other, state_code='NE', expires_on=date(2028, 1, 1))

    assert await _matching(db_session, holds_license_in('mo', PA), active, expired, other) == {
        active.id,
        expired.id,
    }


async def test_related_to_is_any_relationship(db_session):
    sql, remote, licensed, draft_only = [await make_practitioner(db_session) for _ in range(4)]
    await make_application(
        db_session, sql, sql_state_code='MO', status=ApplicationStatus.SUBMITTED, opened_at=AT
    )
    await make_submitted_request(
        db_session,
        await make_eligible_application(db_session, remote),
        remote_state_code='MO',
    )
    await make_qualifying_license(db_session, licensed, state_code='MO')
    await make_application(db_session, draft_only, sql_state_code='MO')

    assert await _matching(db_session, related_to('MO', PA), sql, remote, licensed, draft_only) == {
        sql.id,
        remote.id,
        licensed.id,
    }


async def test_a_predicate_scopes_a_query_correlated_through_another_table(db_session):
    related, unrelated = [await make_practitioner(db_session) for _ in range(2)]
    await make_qualifying_license(db_session, related, state_code='MO')
    requests = [
        await make_submitted_request(
            db_session, await make_eligible_application(db_session, practitioner)
        )
        for practitioner in (related, unrelated)
    ]
    await make_submitted_request(
        db_session,
        await make_eligible_application(db_session, await make_practitioner(db_session)),
        remote_state_code='MO',
    )

    rows = await db_session.scalars(
        select(PrivilegeRequest.id).where(
            related_to('MO', col(PrivilegeRequest.practitioner_id)),
            col(PrivilegeRequest.id).in_([r.id for r in requests]),
        )
    )

    assert set(rows.all()) == {requests[0].id}


async def _relate_by_application(session, practitioner):
    await make_application(
        session, practitioner, sql_state_code='MO', status=ApplicationStatus.SUBMITTED, opened_at=AT
    )


async def _relate_by_request(session, practitioner):
    await make_submitted_request(
        session, await make_eligible_application(session, practitioner), remote_state_code='MO'
    )


async def _relate_by_license(session, practitioner):
    await make_qualifying_license(session, practitioner, state_code='MO')


@pytest.mark.parametrize(
    ('predicate', 'table', 'relate'),
    [
        (has_applied_through, ParticipationApplication, _relate_by_application),
        (has_submitted_privilege_request_to, PrivilegeRequest, _relate_by_request),
        (holds_license_in, QualifyingLicense, _relate_by_license),
    ],
)
async def test_a_predicate_scopes_a_query_on_its_own_table(db_session, predicate, table, relate):
    related, unrelated = [await make_practitioner(db_session) for _ in range(2)]
    await relate(db_session, related)
    await make_submitted_request(db_session, await make_eligible_application(db_session, unrelated))

    rows = await db_session.scalars(
        select(table.practitioner_id).where(
            predicate('MO', col(table.practitioner_id)),
            col(table.practitioner_id).in_([related.id, unrelated.id]),
        )
    )

    assert set(rows.all()) == {related.id}
