"""The query conditions in ``repo/scope.py`` that decide which PAs a state may see (ADR-0021)."""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.scope import (
    has_applied_through_state,
    has_submitted_privilege_request_to_state,
    holds_license_in_state,
    practitioner_is_related_to_state,
)
from tests.factories import (
    make_application,
    make_eligible_application,
    make_practitioner,
    make_qualifying_license,
    make_submitted_request,
)

_OPENED_AT = datetime(2026, 6, 1, tzinfo=timezone.utc)
_WITHDRAWN_AT = datetime(2026, 6, 5, tzinfo=timezone.utc)
_PRACTITIONER_ID_COLUMN = col(Practitioner.id)


async def _fetch_ids_of_practitioners_matching(
    session: AsyncSession, condition: ColumnElement[bool], *candidates: Practitioner
) -> set[int | None]:
    """Return the IDs of those of ``candidates`` that ``condition`` matches."""
    rows = await session.scalars(
        select(Practitioner.id).where(
            condition, col(Practitioner.id).in_([candidate.id for candidate in candidates])
        )
    )
    return set(rows.all())


@pytest.mark.parametrize(
    ('status', 'application_fields', 'matches'),
    [
        pytest.param(ApplicationStatus.DRAFT, {}, False, id='draft'),
        pytest.param(ApplicationStatus.SUBMITTED, {'opened_at': _OPENED_AT}, True, id='submitted'),
        pytest.param(
            ApplicationStatus.WITHDRAWN,
            {'opened_at': _OPENED_AT, 'withdrawn_at': _WITHDRAWN_AT},
            True,
            id='withdrawn',
        ),
    ],
)
async def test_has_applied_through_state_matches_a_pa_whose_application_names_the_state_unless_it_is_a_draft(
    db_session, status, application_fields, matches
):
    practitioner = await make_practitioner(db_session)
    await make_application(
        db_session,
        practitioner,
        qualifying_license_state_code='NE',
        status=status,
        **application_fields,
    )

    # The state code is given in lower case to show that it matches in either case.
    matched_in_ne = await _fetch_ids_of_practitioners_matching(
        db_session, has_applied_through_state('ne', _PRACTITIONER_ID_COLUMN), practitioner
    )
    matched_in_ks = await _fetch_ids_of_practitioners_matching(
        db_session, has_applied_through_state('KS', _PRACTITIONER_ID_COLUMN), practitioner
    )

    assert matched_in_ne == ({practitioner.id} if matches else set())
    assert matched_in_ks == set()


async def test_has_submitted_privilege_request_to_state_matches_only_a_pa_whose_request_was_paid_for(
    db_session,
):
    """Payment sends a request to the state. One withdrawn after payment still counts; one never paid for does not."""
    unpaid, paid, withdrawn_after_paying, withdrawn_unpaid = [
        await make_practitioner(db_session) for _ in range(4)
    ]
    never_submitted = {'submitted_at': None, 'ql_expires_on_snapshot': None}
    withdrawn = {'status': PrivilegeRequestStatus.WITHDRAWN, 'withdrawn_at': _WITHDRAWN_AT}
    for practitioner, request_fields in [
        (unpaid, {'status': PrivilegeRequestStatus.PENDING_PAYMENT, **never_submitted}),
        (paid, {}),
        (withdrawn_after_paying, withdrawn),
        (withdrawn_unpaid, {**withdrawn, **never_submitted}),
    ]:
        application = await make_eligible_application(db_session, practitioner)
        await make_submitted_request(
            db_session, application, remote_state_code='OK', **request_fields
        )
    candidates = (unpaid, paid, withdrawn_after_paying, withdrawn_unpaid)

    matched_in_ok = await _fetch_ids_of_practitioners_matching(
        db_session,
        has_submitted_privilege_request_to_state('ok', _PRACTITIONER_ID_COLUMN),
        *candidates,
    )
    matched_in_mo = await _fetch_ids_of_practitioners_matching(
        db_session,
        has_submitted_privilege_request_to_state('MO', _PRACTITIONER_ID_COLUMN),
        *candidates,
    )

    assert matched_in_ok == {paid.id, withdrawn_after_paying.id}
    assert matched_in_mo == set()


async def test_holds_license_in_state_matches_a_pa_licensed_in_the_state_whatever_the_license_status(
    db_session,
):
    active_in_mo, expired_in_mo, licensed_in_ne = [
        await make_practitioner(db_session) for _ in range(3)
    ]
    await make_qualifying_license(db_session, active_in_mo, state_code='MO')
    await make_qualifying_license(
        db_session, expired_in_mo, state_code='MO', state_reported_status='expired'
    )
    await make_qualifying_license(
        db_session, licensed_in_ne, state_code='NE', expires_on=date(2028, 1, 1)
    )

    matched = await _fetch_ids_of_practitioners_matching(
        db_session,
        holds_license_in_state('mo', _PRACTITIONER_ID_COLUMN),
        active_in_mo,
        expired_in_mo,
        licensed_in_ne,
    )

    assert matched == {active_in_mo.id, expired_in_mo.id}


async def test_practitioner_is_related_to_state_matches_a_pa_with_any_one_of_the_three_relationships(
    db_session,
):
    applied_through_mo, requested_privilege_in_mo, licensed_in_mo, drafted_for_mo = [
        await make_practitioner(db_session) for _ in range(4)
    ]
    await _apply_through_mo(db_session, applied_through_mo)
    await _submit_privilege_request_to_mo(db_session, requested_privilege_in_mo)
    await _make_license_in_mo(db_session, licensed_in_mo)
    await make_application(db_session, drafted_for_mo, qualifying_license_state_code='MO')

    matched = await _fetch_ids_of_practitioners_matching(
        db_session,
        practitioner_is_related_to_state('MO', _PRACTITIONER_ID_COLUMN),
        applied_through_mo,
        requested_privilege_in_mo,
        licensed_in_mo,
        drafted_for_mo,
    )

    assert matched == {applied_through_mo.id, requested_privilege_in_mo.id, licensed_in_mo.id}


async def test_practitioner_is_related_to_state_filters_a_query_on_another_table_by_that_tables_practitioner_id_column(
    db_session,
):
    """A route gives a condition the column of its own query that holds the PA's ID; here that is ``privilege_requests.practitioner_id``."""
    related, unrelated = [await make_practitioner(db_session) for _ in range(2)]
    await _make_license_in_mo(db_session, related)
    requests = [
        await make_submitted_request(
            db_session, await make_eligible_application(db_session, practitioner)
        )
        for practitioner in (related, unrelated)
    ]
    # A third PA is related to MO; that must not make the unrelated PA's request match.
    await _submit_privilege_request_to_mo(db_session, await make_practitioner(db_session))

    rows = await db_session.scalars(
        select(PrivilegeRequest.id).where(
            practitioner_is_related_to_state('MO', col(PrivilegeRequest.practitioner_id)),
            col(PrivilegeRequest.id).in_([request.id for request in requests]),
        )
    )

    assert set(rows.all()) == {requests[0].id}


async def _apply_through_mo(session: AsyncSession, practitioner: Practitioner) -> None:
    await make_application(
        session,
        practitioner,
        qualifying_license_state_code='MO',
        status=ApplicationStatus.SUBMITTED,
        opened_at=_OPENED_AT,
    )


async def _submit_privilege_request_to_mo(
    session: AsyncSession, practitioner: Practitioner
) -> None:
    await make_submitted_request(
        session, await make_eligible_application(session, practitioner), remote_state_code='MO'
    )


async def _make_license_in_mo(session: AsyncSession, practitioner: Practitioner) -> None:
    await make_qualifying_license(session, practitioner, state_code='MO')


@pytest.mark.parametrize(
    ('condition_for', 'table', 'form_relationship_with_mo'),
    [
        (has_applied_through_state, ParticipationApplication, _apply_through_mo),
        (
            has_submitted_privilege_request_to_state,
            PrivilegeRequest,
            _submit_privilege_request_to_mo,
        ),
        (holds_license_in_state, QualifyingLicense, _make_license_in_mo),
    ],
)
async def test_each_condition_filters_a_query_on_the_same_table_the_condition_reads(
    db_session, condition_for, table, form_relationship_with_mo
):
    """Each condition reads its table under an alias, so that a route whose query selects from that table can still use it."""
    related, unrelated = [await make_practitioner(db_session) for _ in range(2)]
    await form_relationship_with_mo(db_session, related)
    await make_submitted_request(
        db_session,
        await make_eligible_application(db_session, unrelated),
        remote_state_code='OK',
    )

    rows = await db_session.scalars(
        select(table.practitioner_id).where(
            condition_for('MO', col(table.practitioner_id)),
            col(table.practitioner_id).in_([related.id, unrelated.id]),
        )
    )

    assert set(rows.all()) == {related.id}
