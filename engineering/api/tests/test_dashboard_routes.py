"""The PA's dashboard: what it shows, read from the database, and why an action is unavailable."""

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.repo import history
from licensing_api.repo.adverse_action import AdverseActionTarget
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.participation_application import ApplicationStatus, ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import QualifyingLicense
from tests.conftest import AuthHeaderBuilder
from tests.factories import (
    get_system_user_id,
    make_adverse_action,
    make_application,
    make_eligible_application,
    make_privilege,
    make_qualifying_license,
    make_submitted_request,
    make_user,
)
from tests.route_helpers import make_pa_with_sign_in_email_on_app_event_loop, run_on_app_event_loop

_DASHBOARD_ENDPOINT = '/api/me/dashboard'
# When the state of qualifying license received each application these tests insert.
_OPENED_AT = datetime(2026, 10, 1, tzinfo=timezone.utc)
# The last day to resubmit an application opened at _OPENED_AT and then asked for information.
# _OPENED_AT is midnight UTC on Oct 1, which is Sep 30 in the compact's time zone, and the last
# day is 60 days after the day the application was opened (Rule 3 §3.7(a)(1)).
_LAST_DAY_TO_RESUBMIT = '2026-11-29'
_INFORMATION_REQUEST_NOTE = 'Upload your NCCPA certificate.'
# make_privilege issues at midnight UTC on June 3, which is June 2 in the compact's time zone.
_ISSUED_ON = '2026-06-02'


@pytest.fixture
def pa(client: TestClient, route_db_session: AsyncSession) -> tuple[str, Practitioner]:
    """Insert a PA with no applications. Return their sign-in email and practitioner record."""

    return make_pa_with_sign_in_email_on_app_event_loop(client, route_db_session)


def _read_dashboard(client: TestClient, pa_auth_header: AuthHeaderBuilder, email: str) -> dict:
    response = client.get(_DASHBOARD_ENDPOINT, headers=pa_auth_header(email))
    assert response.status_code == 200, response.json()
    return response.json()['data']


async def _move_application_to_status(
    session: AsyncSession,
    application: ParticipationApplication,
    to_status: ApplicationStatus,
    event: EventType,
    moved_by_user_id: int,
    **fields: object,
) -> None:
    """Move the application to ``to_status`` as the user ``moved_by_user_id``, writing history and ``event`` as the routes do. ``fields`` are set in the same change."""
    ctx = ChangeContext(moved_by_user_id, 'req-dash')
    await move_application_to_status(session, ctx, application, to_status, event, **fields)


async def _insert_submitted_application(
    session: AsyncSession, practitioner: Practitioner
) -> ParticipationApplication:
    """Insert an application and submit it at ``_OPENED_AT`` the way the route does, so that its history starts as the route's does. Return the application."""
    application = await make_application(session, practitioner)
    await _move_application_to_status(
        session,
        application,
        ApplicationStatus.SUBMITTED,
        EventType.APPLICATION_SUBMITTED,
        await get_system_user_id(session),
        opened_at=_OPENED_AT,
        sworn_name='Pat Assistant',
        sworn_at=_OPENED_AT,
    )
    return application


async def _request_information_on_application(
    session: AsyncSession, application: ParticipationApplication, note: str
) -> None:
    """Move a submitted application to waiting on information, with ``note`` as what the state asks for."""
    await _move_application_to_status(
        session,
        application,
        ApplicationStatus.INFO_REQUESTED,
        EventType.APPLICATION_INFO_REQUESTED,
        await get_system_user_id(session),
        request_note=note,
    )


def test_a_pa_with_no_application_is_offered_participation(client, pa_auth_header, pa):
    email, _ = pa

    assert _read_dashboard(client, pa_auth_header, email) == {
        'qualifying_license': None,
        'applications': [],
        'privileges': [],
        'privilege_requests': [],
        'primary_action': {'kind': 'apply_for_participation', 'available': True, 'reasons': []},
    }


@pytest.mark.parametrize(
    ('status', 'fields_the_database_requires_in_that_status'),
    [
        ('draft', {}),
        (
            'denied',
            {
                'opened_at': _OPENED_AT,
                'decided_at': _OPENED_AT,
                'denial_reason_code': 'nccpa_not_current',
            },
        ),
        ('withdrawn', {'opened_at': _OPENED_AT, 'withdrawn_at': _OPENED_AT}),
    ],
    ids=['draft', 'denied', 'withdrawn'],
)
def test_a_pa_whose_only_application_is_a_draft_denied_or_withdrawn_is_offered_participation(
    client,
    pa_auth_header,
    route_db_session,
    pa,
    status,
    fields_the_database_requires_in_that_status,
):
    email, practitioner = pa
    fields = dict(fields_the_database_requires_in_that_status)
    if status == 'denied':
        fields['decided_by'] = practitioner.created_by
    run_on_app_event_loop(
        client,
        lambda: make_application(route_db_session, practitioner, status=status, **fields),
    )

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_participation',
        'available': True,
        'reasons': [],
    }


@pytest.mark.parametrize(
    ('status', 'reason'),
    [('submitted', 'application_in_review'), ('info_requested', 'information_requested')],
    ids=['submitted', 'info_requested'],
)
def test_applying_for_privileges_is_unavailable_while_the_state_has_not_decided_the_application(
    client, pa_auth_header, route_db_session, pa, status, reason
):
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session, practitioner, status=status, opened_at=_OPENED_AT
        ),
    )

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_privileges',
        'available': False,
        'reasons': ['not_yet_eligible', reason],
    }


def test_a_pa_whose_eligibility_was_withdrawn_may_apply_again(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: make_eligible_application(
            route_db_session,
            practitioner,
            status=ApplicationStatus.ELIGIBILITY_WITHDRAWN,
            eligibility_withdrawn_at=_OPENED_AT,
            eligibility_withdrawal_reason='License revoked',
        ),
    )

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_participation',
        'available': True,
        'reasons': [],
    }


def test_a_pa_whose_eligibility_was_withdrawn_sees_when_and_not_the_reason(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: make_eligible_application(
            route_db_session,
            practitioner,
            status=ApplicationStatus.ELIGIBILITY_WITHDRAWN,
            eligibility_withdrawn_at=datetime(2026, 12, 14, 17, tzinfo=timezone.utc),
            eligibility_withdrawal_reason='License revoked',
        ),
    )

    dashboard = _read_dashboard(client, pa_auth_header, email)

    [application] = dashboard['applications']
    assert application['eligibility_withdrawn_at'] == '2026-12-14T17:00:00Z'
    assert 'License revoked' not in str(dashboard)


def test_an_eligible_pa_may_apply_for_privileges(client, pa_auth_header, route_db_session, pa):
    email, practitioner = pa
    run_on_app_event_loop(client, lambda: make_eligible_application(route_db_session, practitioner))

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_privileges',
        'available': True,
        'reasons': [],
    }


def test_an_eligible_pa_with_a_submitted_application_to_change_state_may_apply_for_privileges(
    client, pa_auth_header, route_db_session, pa
):
    """The PA stays eligible through their current state until the new state decides (Rule 3 §3.6)."""
    email, practitioner = pa

    async def _insert_eligible_application_and_submitted_change_of_state() -> None:
        await make_eligible_application(route_db_session, practitioner)
        await make_application(
            route_db_session,
            practitioner,
            kind='change_qualifying_license_state',
            status='submitted',
            opened_at=_OPENED_AT,
        )

    run_on_app_event_loop(client, _insert_eligible_application_and_submitted_change_of_state)

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_privileges',
        'available': True,
        'reasons': [],
    }


def test_an_adverse_action_against_the_license_makes_applying_for_privileges_unavailable(
    client, pa_auth_header, route_db_session, pa
):
    """A PA cannot be eligible within two years of a restriction on their license (ML §4.A(8)); the dashboard calls this the two-year bar."""
    email, practitioner = pa

    async def _insert_eligible_pa_with_adverse_action_against_license() -> None:
        application = await make_eligible_application(route_db_session, practitioner)
        privilege = await make_privilege(
            route_db_session, await make_submitted_request(route_db_session, application)
        )
        await make_adverse_action(
            route_db_session,
            privilege,
            against=AdverseActionTarget.QUALIFYING_LICENSE,
            privilege_id=None,
            qualifying_license_id=application.qualifying_license_id,
            reporting_state_code='KS',
            effective_from=date(2026, 1, 1),
        )

    run_on_app_event_loop(client, _insert_eligible_pa_with_adverse_action_against_license)

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_privileges',
        'available': False,
        'reasons': ['two_year_bar'],
    }


def test_an_adverse_action_against_the_license_makes_applying_to_participate_unavailable(
    client, pa_auth_header, route_db_session, pa
):
    """The two-year bar (ML §4.A(8)) also stops a PA who has no application from starting one."""
    email, practitioner = pa

    async def _insert_license_with_adverse_action() -> None:
        license = await make_qualifying_license(route_db_session, practitioner)
        await make_adverse_action(
            route_db_session,
            # Stands in for a privilege: this PA has none, and the factory reads only these fields.
            SimpleNamespace(id=None, practitioner_id=practitioner.id, remote_state_code='KS'),  # pyright: ignore[reportArgumentType]
            against=AdverseActionTarget.QUALIFYING_LICENSE,
            privilege_id=None,
            qualifying_license_id=license.id,
            effective_from=date(2026, 1, 1),
        )

    run_on_app_event_loop(client, _insert_license_with_adverse_action)

    assert _read_dashboard(client, pa_auth_header, email)['primary_action'] == {
        'kind': 'apply_for_participation',
        'available': False,
        'reasons': ['two_year_bar'],
    }


def test_the_timeline_has_a_step_for_each_status_change_and_none_for_other_changes(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_request_information_then_change_license_number() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )
        # A history row that changes no status.
        ctx = ChangeContext(await get_system_user_id(route_db_session), 'req-dash')
        before = history.snapshot_entity(application)
        application.claimed_license_number = 'PA-9'
        await history.write_history(route_db_session, ctx, application, before=before)

    run_on_app_event_loop(client, _submit_request_information_then_change_license_number)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert [(step['kind'], step['status'], step['note']) for step in application['timeline']] == [
        ('applied', 'submitted', None),
        ('info_requested', 'info_requested', _INFORMATION_REQUEST_NOTE),
    ]


def test_an_application_waiting_on_information_shows_the_last_day_to_resubmit(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_then_request_information() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )

    run_on_app_event_loop(client, _submit_then_request_information)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert application['resubmit_by'] == _LAST_DAY_TO_RESUBMIT


def test_the_timeline_names_a_resubmission_and_a_withdrawal_by_the_pa(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_request_information_resubmit_then_withdraw_as_the_pa() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )
        await _move_application_to_status(
            route_db_session,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
            practitioner.user_id,
        )
        await _move_application_to_status(
            route_db_session,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            practitioner.user_id,
            withdrawn_at=_OPENED_AT,
        )

    run_on_app_event_loop(client, _submit_request_information_resubmit_then_withdraw_as_the_pa)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert [step['kind'] for step in application['timeline']] == [
        'applied',
        'info_requested',
        'resubmitted',
        'withdrawn_by_pa',
    ]


def test_an_application_withdrawn_while_waiting_on_information_has_no_last_day_to_resubmit(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_request_information_then_withdraw() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )
        await _move_application_to_status(
            route_db_session,
            application,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            practitioner.user_id,
            withdrawn_at=_OPENED_AT,
        )

    run_on_app_event_loop(client, _submit_request_information_then_withdraw)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert application['resubmit_by'] is None


def test_each_information_request_in_the_timeline_keeps_its_own_note_even_when_two_are_worded_alike(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    notes = [_INFORMATION_REQUEST_NOTE, _INFORMATION_REQUEST_NOTE, 'Sign page 2.']

    async def _submit_then_request_information_three_times() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(route_db_session, application, notes[0])
        for note in notes[1:]:
            await _move_application_to_status(
                route_db_session,
                application,
                ApplicationStatus.SUBMITTED,
                EventType.APPLICATION_RESUBMITTED,
                practitioner.user_id,
            )
            await _request_information_on_application(route_db_session, application, note)

    run_on_app_event_loop(client, _submit_then_request_information_three_times)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert [(step['kind'], step['note']) for step in application['timeline']] == [
        ('applied', None),
        ('info_requested', notes[0]),
        ('resubmitted', None),
        ('info_requested', notes[1]),
        ('resubmitted', None),
        ('info_requested', notes[2]),
    ]


def test_the_first_step_of_a_second_application_is_named_applied_again(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_and_withdraw_one_application_then_submit_another() -> None:
        first = await _insert_submitted_application(route_db_session, practitioner)
        await _move_application_to_status(
            route_db_session,
            first,
            ApplicationStatus.WITHDRAWN,
            EventType.APPLICATION_WITHDRAWN,
            practitioner.user_id,
            withdrawn_at=_OPENED_AT,
        )
        await _insert_submitted_application(route_db_session, practitioner)

    run_on_app_event_loop(client, _submit_and_withdraw_one_application_then_submit_another)

    second, first = _read_dashboard(client, pa_auth_header, email)['applications']
    assert [step['kind'] for step in second['timeline']] == ['applied_again']
    assert [step['kind'] for step in first['timeline']] == ['applied', 'withdrawn_by_pa']


async def _insert_ks_state_staff_and_return_their_id(session: AsyncSession) -> int:
    """Insert a Kansas state staff user who may write there, and return their ID."""
    ks_state_staff = await make_user(
        session, role='state_staff', state_code='KS', permissions={'KS': ['write']}
    )
    return ks_state_staff.id


# The day after _LAST_DAY_TO_RESUBMIT.
_DAY_AFTER_LAST_DAY_TO_RESUBMIT = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)


async def _withdraw_application(
    session: AsyncSession, application: ParticipationApplication, withdrawn_by_user_id: int
) -> None:
    """Withdraw the application as the user ``withdrawn_by_user_id``, the day after its last day to resubmit."""
    await _move_application_to_status(
        session,
        application,
        ApplicationStatus.WITHDRAWN,
        EventType.APPLICATION_WITHDRAWN,
        withdrawn_by_user_id,
        withdrawn_at=_DAY_AFTER_LAST_DAY_TO_RESUBMIT,
    )


def test_a_withdrawal_by_state_staff_of_an_unanswered_request_shows_the_missed_last_day(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_request_information_then_withdraw_as_state_staff() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )
        ks_state_staff_id = await _insert_ks_state_staff_and_return_their_id(route_db_session)
        await _withdraw_application(route_db_session, application, ks_state_staff_id)

    run_on_app_event_loop(client, _submit_request_information_then_withdraw_as_state_staff)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert (
        [step['kind'] for step in application['timeline']],
        application['resubmit_by'],
    ) == (['applied', 'info_requested', 'withdrawn_by_state'], _LAST_DAY_TO_RESUBMIT)


def test_a_withdrawal_by_state_staff_after_the_pa_resubmitted_shows_no_last_day(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _submit_request_information_resubmit_then_withdraw_as_state_staff() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        await _request_information_on_application(
            route_db_session, application, _INFORMATION_REQUEST_NOTE
        )
        await _move_application_to_status(
            route_db_session,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
            practitioner.user_id,
        )
        ks_state_staff_id = await _insert_ks_state_staff_and_return_their_id(route_db_session)
        await _withdraw_application(route_db_session, application, ks_state_staff_id)

    run_on_app_event_loop(client, _submit_request_information_resubmit_then_withdraw_as_state_staff)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert (
        [step['kind'] for step in application['timeline']],
        application['resubmit_by'],
    ) == (['applied', 'info_requested', 'resubmitted', 'withdrawn_by_state'], None)


async def _submit_request_information_then_withdraw_as_the_system_user(
    session: AsyncSession, practitioner: Practitioner
) -> None:
    """Insert a submitted application for ``practitioner``, ask for information, and withdraw it as the system user the day after the last day to resubmit."""
    application = await _insert_submitted_application(session, practitioner)
    await _request_information_on_application(session, application, _INFORMATION_REQUEST_NOTE)
    await _withdraw_application(session, application, await get_system_user_id(session))


def test_a_withdrawal_by_the_system_user_is_named_withdrawn_in_the_timeline(
    client, pa_auth_header, route_db_session, pa
):
    """The system user is neither the PA nor state staff, so the step names no one."""
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: _submit_request_information_then_withdraw_as_the_system_user(
            route_db_session, practitioner
        ),
    )

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert [step['kind'] for step in application['timeline']] == [
        'applied',
        'info_requested',
        'withdrawn',
    ]


def test_a_withdrawal_by_the_system_user_of_an_unanswered_request_shows_no_last_day(
    client, pa_auth_header, route_db_session, pa
):
    """Only a state may withdraw an application because its request went unanswered (Rule 3 §3.7(a)(1)), so only a withdrawal by state staff shows the last day that was missed."""
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: _submit_request_information_then_withdraw_as_the_system_user(
            route_db_session, practitioner
        ),
    )

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert application['resubmit_by'] is None


def test_a_timeline_step_is_dated_when_the_change_took_effect_not_when_it_was_recorded(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    took_effect_at = datetime(2026, 10, 5, 15, tzinfo=timezone.utc)

    async def _record_a_withdrawal_now_that_took_effect_earlier() -> None:
        application = await _insert_submitted_application(route_db_session, practitioner)
        ctx = ChangeContext(await get_system_user_id(route_db_session), 'req-dash')
        before = history.snapshot_entity(application)
        application.status = ApplicationStatus.WITHDRAWN
        application.withdrawn_at = took_effect_at
        await history.write_history(
            route_db_session, ctx, application, before=before, effective_at=took_effect_at
        )
        await emit_event(route_db_session, ctx, EventType.APPLICATION_WITHDRAWN, application)

    run_on_app_event_loop(client, _record_a_withdrawal_now_that_took_effect_earlier)

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert application['timeline'][-1]['happened_at'] == '2026-10-05T15:00:00Z'


def test_a_denied_application_shows_its_reason_in_words_and_the_detail_the_state_gave(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            status='denied',
            opened_at=_OPENED_AT,
            decided_at=_OPENED_AT,
            decided_by=practitioner.created_by,
            denial_reason_code='nccpa_not_current',
            denial_reason_detail='Lapsed in 2025.',
        ),
    )

    [application] = _read_dashboard(client, pa_auth_header, email)['applications']
    assert (application['denial_reason'], application['denial_reason_detail']) == (
        'Does not hold current NCCPA certification',
        'Lapsed in 2025.',
    )


def test_the_qualifying_license_of_an_eligible_pa_shows_when_its_state_verified_it(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _insert_eligible_application_with_a_kansas_license() -> QualifyingLicense:
        application = await make_eligible_application(
            route_db_session,
            practitioner,
            license_verified_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
        return await route_db_session.get(QualifyingLicense, application.qualifying_license_id)

    license = run_on_app_event_loop(client, _insert_eligible_application_with_a_kansas_license)

    shown = _read_dashboard(client, pa_auth_header, email)['qualifying_license']

    assert shown == {
        'state_code': 'KS',
        'license_number': license.license_number,
        'expires_on': '2027-12-31',
        # The database works the status out from today's date: active until the license expires
        # on 2027-12-31, make_qualifying_license's default, and expired after.
        'status': 'active' if date.today() <= date(2027, 12, 31) else 'expired',
        'verified_at': '2026-06-01T00:00:00Z',
    }


def test_a_license_its_new_state_has_not_verified_has_no_verified_date(
    client, pa_auth_header, route_db_session, pa
):
    """A PA changing their state of qualifying license: the new state's application is linked to the license and has not verified it yet."""
    email, practitioner = pa

    async def _insert_superseded_application_and_submitted_change_of_state() -> None:
        earlier = await make_eligible_application(route_db_session, practitioner)
        earlier.status = ApplicationStatus.SUPERSEDED
        earlier.superseded_at = _OPENED_AT
        await make_application(
            route_db_session,
            practitioner,
            kind='change_qualifying_license_state',
            status='submitted',
            opened_at=_OPENED_AT,
            qualifying_license_id=earlier.qualifying_license_id,
        )

    run_on_app_event_loop(client, _insert_superseded_application_and_submitted_change_of_state)

    assert (
        _read_dashboard(client, pa_auth_header, email)['qualifying_license']['verified_at'] is None
    )


async def _insert_issued_privilege(
    session: AsyncSession, practitioner: Practitioner, **privilege_overrides: object
) -> tuple[Privilege, ChangeContext]:
    """Make ``practitioner`` eligible and insert a privilege issued to them, with the history row and event that issuing writes.

    Return the privilege, and the change context it was written with for later changes to it.
    """
    application = await make_eligible_application(session, practitioner)
    privilege = await make_privilege(
        session, await make_submitted_request(session, application), **privilege_overrides
    )
    ctx = ChangeContext(await get_system_user_id(session), 'req-dash')
    await history.write_history(session, ctx, privilege, before=None)
    await emit_event(session, ctx, EventType.PRIVILEGE_ISSUED, privilege)
    return privilege, ctx


def test_an_active_privilege_shows_its_number_and_the_days_until_it_expires(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    privilege, _ = run_on_app_event_loop(
        client, lambda: _insert_issued_privilege(route_db_session, practitioner)
    )

    [shown] = _read_dashboard(client, pa_auth_header, email)['privileges']
    assert (shown['privilege_number'], shown['status']) == (privilege.privilege_number, 'active')
    # Counted from today, so not a fixed number: the privilege expires with the license, on 2027-12-31.
    assert shown['expires_in_days'] > 0


def test_the_history_of_a_privilege_starts_active_on_the_day_it_was_issued(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(client, lambda: _insert_issued_privilege(route_db_session, practitioner))

    [shown] = _read_dashboard(client, pa_auth_header, email)['privileges']

    assert shown['history'] == [{'status': 'active', 'on': _ISSUED_ON, 'reason': None}]


def test_a_deactivated_privilege_is_inactive_from_the_day_the_deactivation_took_effect(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _deactivate_a_privilege_then_add_a_note() -> None:
        privilege, ctx = await _insert_issued_privilege(route_db_session, practitioner)
        before = history.snapshot_entity(privilege)
        privilege.administrator_status = AdministratorStatus.INACTIVE
        privilege.deactivation_reason = DeactivationReason.STATE_DEACTIVATED
        privilege.deactivated_at = datetime(2026, 9, 1, 16, tzinfo=timezone.utc)
        await history.write_history(
            route_db_session, ctx, privilege, before=before, effective_at=privilege.deactivated_at
        )
        # A later change that is not a change of status, which must add nothing to the history shown.
        before = history.snapshot_entity(privilege)
        privilege.deactivation_note = 'Moved away.'
        await history.write_history(route_db_session, ctx, privilege, before=before)
        await emit_event(route_db_session, ctx, EventType.PRIVILEGE_DEACTIVATED, privilege)

    run_on_app_event_loop(client, _deactivate_a_privilege_then_add_a_note)

    [shown] = _read_dashboard(client, pa_auth_header, email)['privileges']
    assert (shown['status'], shown['expires_in_days']) == ('inactive', None)
    assert shown['history'] == [
        {'status': 'active', 'on': _ISSUED_ON, 'reason': None},
        {'status': 'inactive', 'on': '2026-09-01', 'reason': 'state_deactivated'},
    ]


def test_a_privilege_is_encumbered_on_the_days_an_adverse_action_against_it_is_in_force(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _insert_privilege_with_an_ended_and_an_open_adverse_action() -> None:
        privilege, _ = await _insert_issued_privilege(route_db_session, practitioner)
        await make_adverse_action(
            route_db_session,
            privilege,
            effective_from=date(2026, 7, 1),
            effective_until=date(2026, 7, 31),
        )
        await make_adverse_action(route_db_session, privilege, effective_from=date(2026, 9, 15))

    run_on_app_event_loop(client, _insert_privilege_with_an_ended_and_an_open_adverse_action)

    [shown] = _read_dashboard(client, pa_auth_header, email)['privileges']
    assert shown['status'] == 'encumbered'
    # Counted from today, so not a fixed number: the privilege expires with the license, on 2027-12-31.
    assert shown['expires_in_days'] > 0
    assert shown['history'] == [
        {'status': 'active', 'on': _ISSUED_ON, 'reason': None},
        {'status': 'encumbered', 'on': '2026-07-01', 'reason': None},
        {'status': 'active', 'on': '2026-08-01', 'reason': None},
        {'status': 'encumbered', 'on': '2026-09-15', 'reason': None},
    ]


def test_a_privilege_is_expired_from_the_day_after_its_expiry_date(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    run_on_app_event_loop(
        client,
        lambda: _insert_issued_privilege(
            route_db_session, practitioner, expires_on=date(2026, 8, 31)
        ),
    )

    [shown] = _read_dashboard(client, pa_auth_header, email)['privileges']
    assert (shown['status'], shown['expires_in_days']) == ('expired', None)
    assert shown['history'] == [
        {'status': 'active', 'on': _ISSUED_ON, 'reason': None},
        {'status': 'expired', 'on': '2026-09-01', 'reason': None},
    ]


def test_requests_awaiting_payment_or_paid_for_show_in_state_order_and_unpaid_withdrawn_ones_do_not(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    async def _insert_issued_unpaid_denied_submitted_and_withdrawn_requests() -> list[
        PrivilegeRequest
    ]:
        application = await make_eligible_application(route_db_session, practitioner)
        system_id = await get_system_user_id(route_db_session)
        issued = await make_submitted_request(route_db_session, application, remote_state_code='CO')
        await make_privilege(route_db_session, issued)
        awaiting_payment = await make_submitted_request(
            route_db_session,
            application,
            remote_state_code='MO',
            status=PrivilegeRequestStatus.PENDING_PAYMENT,
            submitted_at=None,
        )
        denied = await make_submitted_request(
            route_db_session,
            application,
            remote_state_code='NE',
            status=PrivilegeRequestStatus.DENIED,
            decided_at=datetime(2026, 6, 4, tzinfo=timezone.utc),
            decided_by=system_id,
            denial_reason_code='jurisprudence_not_met',
        )
        submitted = await make_submitted_request(route_db_session, application)
        await make_submitted_request(
            route_db_session,
            application,
            remote_state_code='TX',
            status=PrivilegeRequestStatus.WITHDRAWN,
            submitted_at=None,
            withdrawn_at=datetime(2026, 6, 5, tzinfo=timezone.utc),
        )
        return [issued, awaiting_payment, denied, submitted]

    issued, awaiting_payment, denied, submitted = run_on_app_event_loop(
        client, _insert_issued_unpaid_denied_submitted_and_withdrawn_requests
    )

    assert _read_dashboard(client, pa_auth_header, email)['privilege_requests'] == [
        {
            'id': str(issued.public_id),
            'remote_state_code': 'CO',
            'status': 'issued',
            'submitted_at': '2026-06-02T00:00:00Z',
        },
        {
            'id': str(awaiting_payment.public_id),
            'remote_state_code': 'MO',
            'status': 'pending_payment',
            'submitted_at': None,
        },
        {
            'id': str(denied.public_id),
            'remote_state_code': 'NE',
            'status': 'denied',
            'submitted_at': '2026-06-02T00:00:00Z',
        },
        {
            'id': str(submitted.public_id),
            'remote_state_code': 'OK',
            'status': 'submitted',
            'submitted_at': '2026-06-02T00:00:00Z',
        },
    ]


def test_reading_the_dashboard_without_a_practitioner_record_returns_404(
    client, pa_auth_header, route_db_session
):
    user_without_practitioner = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='licensee')
    )

    response = client.get(
        _DASHBOARD_ENDPOINT, headers=pa_auth_header(user_without_practitioner.email)
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['You have no practitioner record']},
    )


def test_an_application_submitted_after_one_read_shows_on_the_next_read(
    client, pa_auth_header, route_db_session, pa
):
    """The dashboard is not cached: each request reads the PA's records again."""
    email, practitioner = pa
    assert _read_dashboard(client, pa_auth_header, email)['applications'] == []

    run_on_app_event_loop(
        client, lambda: _insert_submitted_application(route_db_session, practitioner)
    )

    assert [
        a['status'] for a in _read_dashboard(client, pa_auth_header, email)['applications']
    ] == ['submitted']
