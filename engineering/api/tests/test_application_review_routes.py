"""A state's staff list the applications naming their state."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest

from licensing_api.context import ChangeContext
from licensing_api.days import get_compact_today
from licensing_api.information_request import get_latest_information_request
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from tests.factories import (
    get_system_user_id,
    make_application,
    make_eligible_application,
    make_practitioner,
    make_user,
)

_KANSAS_APPLICATIONS_ENDPOINT = '/api/states/KS/applications'
_FIRST_PAGE_OF_ONE = {'number': 1, 'size': 25, 'total': 1}
_FIRST_PAGE_OF_TWO = {'number': 1, 'size': 25, 'total': 2}
_RESUBMIT_WITHIN_DAYS = 60


def _run_on_app_event_loop[T](client, coroutine_function: Callable[[], Awaitable[T]]) -> T:
    """Run ``coroutine_function`` on the app's event loop, where ``route_db_session`` lives."""
    return client.portal.call(coroutine_function)


def _make_state_staff_with_grants(client, session, state_code: str, grants: list[str]) -> str:
    """Insert a state staff user holding ``grants`` in their state, and return their email."""
    user = _run_on_app_event_loop(
        client,
        lambda: make_user(
            session, role='state_staff', state_code=state_code, permissions={state_code: grants}
        ),
    )
    return user.email


@pytest.fixture
def ks_state_staff(client, route_db_session) -> str:
    """Kansas staff with no grants: the role alone lets them read the lists."""
    return _make_state_staff_with_grants(client, route_db_session, 'KS', [])


async def _get_time_received_days_ago(session, days: int) -> datetime:
    """17:00 UTC, ``days`` days before today: the same calendar day in the reference time zone."""
    today = await get_compact_today(session)
    return datetime.combine(today - timedelta(days=days), time(17), tzinfo=UTC)


def _make_submitted_application(
    client, session, *, days_ago: int, **overrides: Any
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Sample and their application, which Kansas received ``days_ago`` days ago."""

    async def _insert_practitioner_and_application() -> tuple[
        Practitioner, ParticipationApplication
    ]:
        practitioner = await make_practitioner(
            session, legal_first_name='Jordan', legal_last_name='Sample'
        )
        fields: dict[str, Any] = {
            'sql_state_code': 'KS',
            'status': ApplicationStatus.SUBMITTED,
            'opened_at': await _get_time_received_days_ago(session, days_ago),
        }
        fields.update(overrides)
        return practitioner, await make_application(session, practitioner, **fields)

    return _run_on_app_event_loop(client, _insert_practitioner_and_application)


def _ask_for_information(client, session, application: ParticipationApplication) -> str:
    """Move ``application`` to waiting on the PA, as the system user, and return when the request took effect."""

    async def _move_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note='Please send your transcript.',
        )
        request = await get_latest_information_request(session, application.id)
        return _to_json_time(request.took_effect_at)

    return _run_on_app_event_loop(client, _move_as_system_user)


def _to_json_time(instant: datetime) -> str:
    return instant.isoformat().replace('+00:00', 'Z')


def _build_expected_row(
    practitioner: Practitioner, application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the row the lists return for a submitted application, with ``fields`` replacing the values that differ."""
    return {
        'id': str(application.public_id),
        'practitioner_id': str(practitioner.public_id),
        'name': 'Jordan Sample',
        'status': 'submitted',
        'opened_at': _to_json_time(application.opened_at),
        'requested_at': None,
        'resubmit_by': None,
        'days_left': None,
        'decided_at': None,
        **fields,
    }


def _list_kansas_applications(client, auth_header, email: str, path: str = '') -> dict:
    response = client.get(f'{_KANSAS_APPLICATIONS_ENDPOINT}{path}', headers=auth_header(email))
    assert response.status_code == 200, response.text
    return response.json()


def test_listing_applications_to_review_returns_a_submitted_application_with_its_age(
    client, auth_header, route_db_session, ks_state_staff
):
    practitioner, application = _make_submitted_application(client, route_db_session, days_ago=6)

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == {
        'data': [_build_expected_row(practitioner, application, age_days=6)],
        'page': _FIRST_PAGE_OF_ONE,
    }


def test_listing_applications_to_review_puts_the_oldest_first(
    client, auth_header, route_db_session, ks_state_staff
):
    newer = _make_submitted_application(client, route_db_session, days_ago=1)
    older = _make_submitted_application(client, route_db_session, days_ago=9)

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == {
        'data': [
            _build_expected_row(*older, age_days=9),
            _build_expected_row(*newer, age_days=1),
        ],
        'page': _FIRST_PAGE_OF_TWO,
    }


def test_listing_applications_to_review_leaves_out_drafts_decided_withdrawn_and_other_states(
    client, auth_header, route_db_session, ks_state_staff
):
    async def _insert_applications_kansas_does_not_review() -> None:
        opened_at = await _get_time_received_days_ago(route_db_session, 3)
        await make_application(route_db_session, await make_practitioner(route_db_session))
        await make_eligible_application(route_db_session, await make_practitioner(route_db_session))
        await make_application(
            route_db_session,
            await make_practitioner(route_db_session),
            status=ApplicationStatus.WITHDRAWN,
            opened_at=opened_at,
            withdrawn_at=opened_at,
        )
        await make_application(
            route_db_session,
            await make_practitioner(route_db_session),
            status=ApplicationStatus.SUBMITTED,
            opened_at=opened_at,
            sql_state_code='OK',
        )

    _run_on_app_event_loop(client, _insert_applications_kansas_does_not_review)

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == {
        'data': [],
        'page': {'number': 1, 'size': 25, 'total': 0},
    }


@pytest.mark.parametrize(
    ('days_ago', 'days_left'),
    [
        pytest.param(5, 55, id='five days after it was received'),
        pytest.param(60, 0, id='on the last day'),
        pytest.param(61, -1, id='the day after the last day'),
    ],
)
def test_an_application_waiting_on_the_pa_is_listed_with_the_days_left_to_answer(
    client, auth_header, route_db_session, ks_state_staff, days_ago, days_left
):
    practitioner, application = _make_submitted_application(
        client, route_db_session, days_ago=days_ago
    )
    requested_at = _ask_for_information(client, route_db_session, application)
    received_on = application.opened_at.date()

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == {
        'data': [
            _build_expected_row(
                practitioner,
                application,
                status='info_requested',
                age_days=days_ago,
                requested_at=requested_at,
                resubmit_by=(received_on + timedelta(days=_RESUBMIT_WITHIN_DAYS)).isoformat(),
                days_left=days_left,
            )
        ],
        'page': _FIRST_PAGE_OF_ONE,
    }


async def _make_application_kansas_decided(
    session, status: ApplicationStatus, decided_at: datetime
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Sample and an application Kansas received on 2026-06-01 and decided at ``decided_at``."""
    practitioner = await make_practitioner(
        session, legal_first_name='Jordan', legal_last_name='Sample'
    )
    fields: dict[str, Any] = {
        'sql_state_code': 'KS',
        # 17:00 UTC is the same calendar day in the reference time zone, so the expected age is exact.
        'opened_at': datetime(2026, 6, 1, 17, tzinfo=UTC),
        'decided_at': decided_at,
    }
    if status == ApplicationStatus.ELIGIBLE:
        return practitioner, await make_eligible_application(session, practitioner, **fields)
    application = await make_application(
        session,
        practitioner,
        status=status,
        decided_by=await get_system_user_id(session),
        denial_reason_code='nccpa_not_current',
        **fields,
    )
    return practitioner, application


def _build_expected_decided_row(
    client, session, practitioner: Practitioner, application: ParticipationApplication
) -> dict[str, Any]:
    today = _run_on_app_event_loop(client, lambda: get_compact_today(session))
    return _build_expected_row(
        practitioner,
        application,
        status=str(application.status),
        age_days=(today - application.opened_at.date()).days,
        decided_at=_to_json_time(application.decided_at),
    )


def test_listing_decided_applications_puts_the_newest_decision_first(
    client, auth_header, route_db_session, ks_state_staff
):
    eligible = _run_on_app_event_loop(
        client,
        lambda: _make_application_kansas_decided(
            route_db_session, ApplicationStatus.ELIGIBLE, datetime(2026, 6, 2, tzinfo=UTC)
        ),
    )
    not_eligible = _run_on_app_event_loop(
        client,
        lambda: _make_application_kansas_decided(
            route_db_session, ApplicationStatus.DENIED, datetime(2026, 6, 9, tzinfo=UTC)
        ),
    )

    assert _list_kansas_applications(client, auth_header, ks_state_staff, '/decided') == {
        'data': [
            _build_expected_decided_row(client, route_db_session, *not_eligible),
            _build_expected_decided_row(client, route_db_session, *eligible),
        ],
        'page': _FIRST_PAGE_OF_TWO,
    }


def test_listing_decided_applications_leaves_out_one_still_to_review(
    client, auth_header, route_db_session, ks_state_staff
):
    _make_submitted_application(client, route_db_session, days_ago=2)

    assert _list_kansas_applications(client, auth_header, ks_state_staff, '/decided') == {
        'data': [],
        'page': {'number': 1, 'size': 25, 'total': 0},
    }


def test_staff_of_another_state_listing_kansas_applications_returns_403(
    client, auth_header, route_db_session
):
    ok_state_staff = _make_state_staff_with_grants(client, route_db_session, 'OK', [])

    response = client.get(_KANSAS_APPLICATIONS_ENDPOINT, headers=auth_header(ok_state_staff))

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to KS']}


def test_a_pa_listing_kansas_applications_returns_403(client, pa_auth_header, route_db_session):
    pa = _run_on_app_event_loop(client, lambda: make_user(route_db_session, role='licensee'))

    response = client.get(_KANSAS_APPLICATIONS_ENDPOINT, headers=pa_auth_header(pa.email))

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to KS']}
