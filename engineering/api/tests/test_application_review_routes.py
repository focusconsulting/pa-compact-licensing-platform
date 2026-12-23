"""A state's staff list the applications naming their state and read one for review."""

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.days import compact_date_at, get_compact_today
from licensing_api.information_request import get_latest_information_request
from licensing_api.repo.application_transition import move_application_to_status
from licensing_api.repo.attestation import (
    AttestationAppliesTo,
    ParticipationApplicationAttestation,
    select_current_attestations,
)
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.credential_lookup import LookupOutcome, LookupProvider, record_lookup
from licensing_api.repo.document import Document, DocumentOwnerType, build_storage_key
from licensing_api.repo.domain_event import DomainEvent, EventType, emit_event
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.user import User
from licensing_api.routes import application_review_actions
from tests.factories import (
    get_system_user_id,
    make_application,
    make_eligible_application,
    make_practitioner,
    make_qualifying_license,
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


def _ask_for_information(
    client,
    session,
    application: ParticipationApplication,
    request_note: str = 'Please send your transcript.',
) -> str:
    """Move ``application`` to waiting on the PA, as the system user, and return when the request took effect."""

    async def _move_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note=request_note,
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
        'is_incomplete': False,
        'decided_at': None,
        'withdrawn_at': None,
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
    ('days_ago', 'days_left', 'is_incomplete'),
    [
        pytest.param(5, 55, False, id='five days after it was received'),
        pytest.param(60, 0, False, id='on the last day'),
        pytest.param(61, 0, True, id='the day after the last day'),
        pytest.param(90, 0, True, id='a month after the last day'),
    ],
)
def test_an_application_waiting_on_the_pa_is_listed_with_the_days_left_and_is_incomplete_after_them(
    client, auth_header, route_db_session, ks_state_staff, days_ago, days_left, is_incomplete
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
                is_incomplete=is_incomplete,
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


def _make_decided_then_withdrawn_then_decided_applications(client, session) -> list[dict[str, Any]]:
    """Insert an application found not eligible on June 2, one withdrawn on June 5, and one found not eligible on June 9, and return the row of each, oldest first."""

    async def _insert_withdrawn() -> tuple[Practitioner, ParticipationApplication]:
        practitioner = await make_practitioner(
            session, legal_first_name='Jordan', legal_last_name='Sample'
        )
        return practitioner, await make_application(
            session,
            practitioner,
            sql_state_code='KS',
            status=ApplicationStatus.WITHDRAWN,
            opened_at=datetime(2026, 6, 1, 17, tzinfo=UTC),
            withdrawn_at=datetime(2026, 6, 5, tzinfo=UTC),
        )

    def _insert_denied(day: int) -> tuple[Practitioner, ParticipationApplication]:
        return _run_on_app_event_loop(
            client,
            lambda: _make_application_kansas_decided(
                session, ApplicationStatus.DENIED, datetime(2026, 6, day, tzinfo=UTC)
            ),
        )

    first, withdrawn, last = (
        _insert_denied(2),
        _run_on_app_event_loop(client, _insert_withdrawn),
        _insert_denied(9),
    )
    today = _run_on_app_event_loop(client, lambda: get_compact_today(session))
    return [
        _build_expected_decided_row(client, session, *first),
        _build_expected_row(
            *withdrawn,
            status='withdrawn',
            age_days=(today - date(2026, 6, 1)).days,
            withdrawn_at='2026-06-05T00:00:00Z',
        ),
        _build_expected_decided_row(client, session, *last),
    ]


def test_listing_decided_applications_places_a_withdrawn_one_by_the_day_it_was_withdrawn(
    client, auth_header, route_db_session, ks_state_staff
):
    oldest_first = _make_decided_then_withdrawn_then_decided_applications(client, route_db_session)

    newest_first = _list_kansas_applications(client, auth_header, ks_state_staff, '/decided')
    ascending = _list_kansas_applications(
        client, auth_header, ks_state_staff, '/decided?sort=decided_at'
    )

    assert newest_first['data'] == oldest_first[::-1]
    assert ascending['data'] == oldest_first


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


_NO_SUCH_APPLICATION = {'code': 'NOT_FOUND', 'details': ['No such application in this state']}
_LICENSE_NOT_ON_RECORD = {
    'claimed_number': 'PA-000123',
    'claimed_expires_on': '2027-06-30',
    'on_record': None,
    'number_matches': False,
    'expiry_matches': False,
    'on_record_belongs_to_another_pa': False,
    'fsmb': None,
}


# Every active reason for finding a PA not eligible except "Other", in the order staff choose from.
_DENIAL_REASONS_TO_CHOOSE_FROM = [
    {'code': 'program_not_accredited', 'label': 'Did not graduate from an accredited PA program'},
    {'code': 'nccpa_not_current', 'label': 'Does not hold current NCCPA certification'},
    {'code': 'conviction', 'label': 'Has a felony or misdemeanor conviction'},
    {
        'code': 'controlled_substance_action',
        'label': 'Controlled substance license, permit, or registration suspended or revoked',
    },
    {'code': 'no_unique_identifier', 'label': 'Does not have the required unique identifier'},
    {'code': 'no_qualifying_license', 'label': 'Does not hold a qualifying license'},
    {
        'code': 'license_revoked_or_restricted',
        'label': 'License revoked, limited, or restricted due to an adverse action',
    },
    {
        'code': 'within_two_years_of_restriction',
        'label': 'Fewer than two years since a restriction ended',
    },
]

_JORDAN_ALEX_SAMPLE_PROFILE: dict[str, Any] = {
    'legal_first_name': 'Jordan',
    'legal_middle_name': 'Alex',
    'legal_last_name': 'Sample',
    'date_of_birth': date(1988, 3, 14),
    'correspondence_email': 'jordan@sample-pa.example',
    'residence_line1': '100 Sample Street',
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'nccpa_certification_number': '1234567',
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
}
_TRANSCRIPT_FILE: dict[str, Any] = {
    'file_name': 'transcript.pdf',
    'content_type': 'application/pdf',
    'size_bytes': 1,
    'kind': 'proof',
    'scan_status': 'clean',
}
_STATEMENTS_ACCEPTED_AT = datetime(2026, 10, 14, 12, tzinfo=UTC)


@pytest.fixture
def ks_staff_who_may_review(client, route_db_session) -> str:
    return _make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private', 'write'])


def _make_application_with_full_profile(
    client, session, **application_fields: Any
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Alex Sample with every profile field, and their application, which Kansas received 6 days ago."""

    async def _insert_practitioner_and_application() -> tuple[
        Practitioner, ParticipationApplication
    ]:
        practitioner = await make_practitioner(session, **_JORDAN_ALEX_SAMPLE_PROFILE)
        fields: dict[str, Any] = {
            'sql_state_code': 'KS',
            'status': ApplicationStatus.SUBMITTED,
            'opened_at': await _get_time_received_days_ago(session, 6),
            'claimed_license_number': 'PA-000123',
            'claimed_license_expires_on': date(2027, 6, 30),
            'sworn_name': 'Jordan Alex Sample',
            **application_fields,
        }
        return practitioner, await make_application(session, practitioner, **fields)

    return _run_on_app_event_loop(client, _insert_practitioner_and_application)


def _build_expected_case(
    practitioner: Practitioner, application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the case of an application from ``_make_application_with_full_profile`` whose license is not in Kansas's records, with ``fields`` replacing the values that differ."""
    return {
        **_build_expected_row(practitioner, application, age_days=6),
        'license': _LICENSE_NOT_ON_RECORD,
        'personal': {
            'legal_name': 'Jordan Alex Sample',
            'date_of_birth': '1988-03-14',
            'correspondence_email': 'jordan@sample-pa.example',
            'phone': None,
            'residence_line1': '100 Sample Street',
            'residence_line2': None,
            'residence_city': 'Sample City',
            'residence_region': 'KS',
            'residence_postal_code': '66002',
            'other_names': [],
            'npi': None,
            'nccpa_certification_number': '1234567',
            'nccpa_certification_status': None,
            'nccpa_certification_expires_on': None,
            'pa_program_name': 'Sample University PA program',
            'pa_program_graduation_year': 2015,
            'verified': {},
        },
        'certification': None,
        'statements': [],
        'sworn_name': 'Jordan Alex Sample',
        'sworn_at': _to_json_time(application.sworn_at),
        'information_requests': [],
        'earlier_denial': None,
        'answer_by_if_asked': (
            application.opened_at.date() + timedelta(days=_RESUBMIT_WITHIN_DAYS)
        ).isoformat(),
        'may_review': True,
        'may_withdraw': False,
        'may_find_eligible': False,
        'denial_reasons': _DENIAL_REASONS_TO_CHOOSE_FROM,
        **fields,
    }


def _read_application_case(
    client, auth_header, email: str, application: ParticipationApplication
) -> dict:
    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}', headers=auth_header(email)
    )
    assert response.status_code == 200, response.text
    return response.json()['data']


def _make_kansas_license_on_record(
    client, session, practitioner: Practitioner, expires_on: date, **license_fields: Any
) -> dict[str, Any]:
    """Insert Kansas's record of license PA-000123, linked to ``practitioner``, and return it as the case shows it.

    ``license_fields`` replace the record's other columns.
    """

    async def _insert_license() -> dict[str, Any]:
        license = await make_qualifying_license(
            session,
            practitioner,
            state_code='KS',
            license_number='PA-000123',
            issued_on=date(2021, 7, 1),
            expires_on=expires_on,
            **license_fields,
        )
        return {
            'license_number': 'PA-000123',
            'expires_on': expires_on.isoformat(),
            'issued_on': '2021-07-01',
            'status': 'active',
            'is_unrestricted': True,
            'source': 'manual',
            'as_of': _to_json_time(license.updated_at or license.created_at),
        }

    return _run_on_app_event_loop(client, _insert_license)


def test_reading_an_application_returns_the_pa_s_details_and_no_record_of_a_license_the_state_does_not_hold(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(practitioner, application)


def test_a_license_in_the_state_s_records_with_the_same_number_and_date_matches_on_both(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    on_record = _make_kansas_license_on_record(
        client, route_db_session, practitioner, expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == {
        'claimed_number': 'PA-000123',
        'claimed_expires_on': '2027-06-30',
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
        'on_record_belongs_to_another_pa': False,
        'fsmb': None,
    }


def test_a_license_number_typed_in_small_letters_with_spaces_still_finds_the_state_s_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=' pa-000123 '
    )
    on_record = _make_kansas_license_on_record(
        client, route_db_session, practitioner, expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == {
        'claimed_number': ' pa-000123 ',
        'claimed_expires_on': '2027-06-30',
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
        'on_record_belongs_to_another_pa': False,
        'fsmb': None,
    }


def test_a_license_expiring_on_a_different_date_than_the_pa_gave_matches_on_number_only(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    on_record = _make_kansas_license_on_record(
        client, route_db_session, practitioner, expires_on=date(2028, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == {
        'claimed_number': 'PA-000123',
        'claimed_expires_on': '2027-06-30',
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': False,
        'on_record_belongs_to_another_pa': False,
        'fsmb': None,
    }


def test_a_license_in_the_state_s_records_linked_to_no_pa_matches_the_license_the_pa_gave(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    on_record = _make_kansas_license_on_record(
        client, route_db_session, practitioner, expires_on=date(2027, 6, 30), practitioner_id=None
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == {
        'claimed_number': 'PA-000123',
        'claimed_expires_on': '2027-06-30',
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
        'on_record_belongs_to_another_pa': False,
        'fsmb': None,
    }


def test_a_license_in_the_state_s_records_linked_to_another_pa_matches_on_neither_and_is_flagged(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    another_pa = _run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))
    on_record = _make_kansas_license_on_record(
        client, route_db_session, another_pa, expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == {
        'claimed_number': 'PA-000123',
        'claimed_expires_on': '2027-06-30',
        'on_record': on_record,
        'number_matches': False,
        'expiry_matches': False,
        'on_record_belongs_to_another_pa': True,
        'fsmb': None,
    }


def test_an_application_that_gave_no_license_number_shows_no_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=None
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {'claimed_number': None}


def test_reading_an_application_lists_the_other_names_the_pa_uses_now(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)

    async def _insert_one_current_and_one_removed_name() -> None:
        system_id = await get_system_user_id(route_db_session)
        for last_name, removed_at in (
            ('Example', None),
            ('Former', datetime(2026, 1, 1, tzinfo=UTC)),
        ):
            route_db_session.add(
                PractitionerOtherName(
                    practitioner_id=practitioner.id,
                    first_name='Jordan',
                    last_name=last_name,
                    removed_at=removed_at,
                    created_by=system_id,
                )
            )
        await route_db_session.flush()

    _run_on_app_event_loop(client, _insert_one_current_and_one_removed_name)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['personal']['other_names'] == ['Jordan Example']


async def _accept_every_current_statement(
    session, application: ParticipationApplication
) -> list[dict[str, str]]:
    """Record that the PA accepted each statement an applicant accepts, and return them as the case shows them."""
    system_id = await get_system_user_id(session)
    current = await session.scalars(select_current_attestations(AttestationAppliesTo.PARTICIPATION))
    statements = []
    for attestation in current.all():
        session.add(
            ParticipationApplicationAttestation(
                participation_application_id=application.id,
                attestation_code=attestation.code,
                attestation_version=attestation.version,
                accepted_at=_STATEMENTS_ACCEPTED_AT,
                created_by=system_id,
            )
        )
        statements.append(
            {
                'code': attestation.code,
                'text': attestation.text,
                'accepted_at': _to_json_time(_STATEMENTS_ACCEPTED_AT),
            }
        )
    await session.flush()
    return statements


def test_reading_an_application_returns_each_statement_the_pa_agreed_to_with_its_words(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    statements = _run_on_app_event_loop(
        client, lambda: _accept_every_current_statement(route_db_session, application)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    # The migrations seed the four statements a PA accepts to apply.
    assert len(statements) == 4
    assert case['statements'] == statements


def test_reading_an_application_writes_an_audit_entry_naming_the_reader(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)

    _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    async def _fetch_application_read_entries() -> list[tuple[str, int | None, str]]:
        statement = (
            select(AuditLogEntry, col(User.email))
            .join(User, col(User.id) == col(AuditLogEntry.actor_user_id))
            .where(col(AuditLogEntry.action) == 'participation_application.read')
        )
        rows = (await route_db_session.execute(statement)).all()
        return [(entry.entity_type, entry.entity_id, email) for entry, email in rows]

    assert _run_on_app_event_loop(client, _fetch_application_read_entries) == [
        ('participation_applications', application.id, ks_staff_who_may_review)
    ]


def test_staff_without_the_read_private_permission_reading_an_application_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    ks_staff_with_write_only = _make_state_staff_with_grants(
        client, route_db_session, 'KS', ['write']
    )

    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}',
        headers=auth_header(ks_staff_with_write_only),
    )

    assert response.status_code == 403
    assert response.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }


def test_staff_without_the_write_permission_reading_an_application_may_not_review_it(
    client, auth_header, route_db_session
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    ks_staff_with_read_private_only = _make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    )

    case = _read_application_case(client, auth_header, ks_staff_with_read_private_only, application)

    assert case == _build_expected_case(practitioner, application, may_review=False)


def test_reading_another_state_s_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_application_with_full_profile(
        client, route_db_session, sql_state_code='OK'
    )

    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{oklahoma_application.public_id}',
        headers=auth_header(ks_staff_who_may_review),
    )

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION


def test_reading_a_draft_the_pa_has_not_submitted_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, draft = _make_application_with_full_profile(
        client, route_db_session, status=ApplicationStatus.DRAFT, opened_at=None
    )

    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{draft.public_id}',
        headers=auth_header(ks_staff_who_may_review),
    )

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION


def _attach_document_as_the_pa(client, session, application: ParticipationApplication) -> dict:
    """Insert a clean PDF attached to ``application``, and return it as the case shows it."""

    async def _insert_document() -> dict:
        document = Document(
            **_TRANSCRIPT_FILE,
            owner_type=DocumentOwnerType.PARTICIPATION_APPLICATION,
            owner_id=application.id,
            storage_key=build_storage_key(application.public_id),
            scanned_version_id='v1',
            created_by=await get_system_user_id(session),
        )
        session.add(document)
        await session.flush()
        return {
            'id': str(document.public_id),
            **_TRANSCRIPT_FILE,
            'created_at': _to_json_time(document.created_at),
        }

    return _run_on_app_event_loop(client, _insert_document)


def _resubmit_with_reply(client, session, application: ParticipationApplication, reply: str) -> str:
    """Move ``application`` back to submitted with the PA's reply, as the system user, and return when the reply took effect."""

    async def _move_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
            response_note=reply,
        )
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id).desc())
            .limit(1)
        )
        return _to_json_time((await session.scalars(statement)).one().took_effect_at)

    return _run_on_app_event_loop(client, _move_as_system_user)


def test_an_application_shows_each_request_newest_first_and_the_reply_with_the_file_sent_with_it(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    first_asked_at = _ask_for_information(client, route_db_session, application)
    transcript = _attach_document_as_the_pa(client, route_db_session, application)
    replied_at = _resubmit_with_reply(
        client, route_db_session, application, 'My transcript is attached.'
    )
    second_asked_at = _ask_for_information(
        client, route_db_session, application, 'The transcript has no graduation date.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['information_requests'] == [
        {
            'requested_at': second_asked_at,
            'asked_by': None,
            'asked_by_caller': False,
            'note': 'The transcript has no graduation date.',
            'replied_at': None,
            'reply': None,
            'documents': [],
        },
        {
            'requested_at': first_asked_at,
            'asked_by': None,
            'asked_by_caller': False,
            'note': 'Please send your transcript.',
            'replied_at': replied_at,
            'reply': 'My transcript is attached.',
            'documents': [transcript],
        },
    ]


def test_an_application_waiting_on_the_pa_may_not_be_reviewed(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    _ask_for_information(client, route_db_session, application)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert (case['status'], case['may_review']) == ('info_requested', False)


def test_a_first_submission_in_an_application_s_history_is_not_shown_as_a_reply(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """A reply is a submission that follows a request. The first submission follows none."""
    _, draft = _make_application_with_full_profile(
        client, route_db_session, status=ApplicationStatus.DRAFT, opened_at=None
    )

    async def _submit_as_system_user() -> None:
        received_at = await _get_time_received_days_ago(route_db_session, 6)
        ctx = ChangeContext(await get_system_user_id(route_db_session), 'req-review-test')
        await move_application_to_status(
            route_db_session,
            ctx,
            draft,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_SUBMITTED,
            opened_at=received_at,
            sworn_at=received_at,
        )

    _run_on_app_event_loop(client, _submit_as_system_user)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, draft)

    assert case['information_requests'] == []


def test_a_pa_applying_again_after_being_found_not_eligible_shows_the_earlier_decision(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    _run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            sql_state_code='KS',
            status=ApplicationStatus.DENIED,
            opened_at=datetime(2026, 1, 5, tzinfo=UTC),
            decided_at=datetime(2026, 1, 9, tzinfo=UTC),
            decided_by=practitioner.created_by,
            denial_reason_code='nccpa_not_current',
        ),
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['earlier_denial'] == {
        'practitioner_id': str(practitioner.public_id),
        'opened_at': '2026-01-05T00:00:00Z',
        'decided_at': '2026-01-09T00:00:00Z',
    }


_ALREADY_WAITING_ON_THE_PA_REFUSAL = {
    'code': 'INVALID_TRANSITION',
    'details': ['An application that is info_requested cannot become info_requested'],
}


def _post_information_request(
    client, auth_header, email: str, application: ParticipationApplication, body: dict[str, Any]
):
    return client.post(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}/information-requests',
        json=body,
        headers=auth_header(email),
    )


def _fetch_latest_history_row(
    client, session, application: ParticipationApplication
) -> ParticipationApplicationHistory:
    async def _fetch() -> ParticipationApplicationHistory:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id).desc())
            .limit(1)
        )
        return (await session.scalars(statement)).one()

    return _run_on_app_event_loop(client, _fetch)


def _fetch_application_event_types(
    client, session, application: ParticipationApplication
) -> list[str]:
    async def _fetch() -> list[str]:
        statement = select(DomainEvent.type).where(
            col(DomainEvent.aggregate_type) == 'participation_applications',
            col(DomainEvent.aggregate_id) == application.id,
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def test_asking_for_information_returns_201_and_the_application_waiting_on_the_pa(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_submitted_application(client, route_db_session, days_ago=6)
    received_on = application.opened_at.date()

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.'},
    )

    assert response.status_code == 201, response.text
    request_row = _fetch_latest_history_row(client, route_db_session, application)
    assert response.json() == {
        'data': _build_expected_row(
            practitioner,
            application,
            status='info_requested',
            age_days=6,
            requested_at=_to_json_time(request_row.took_effect_at),
            resubmit_by=(received_on + timedelta(days=_RESUBMIT_WITHIN_DAYS)).isoformat(),
            days_left=_RESUBMIT_WITHIN_DAYS - 6,
        )
    }


def test_asking_for_information_stores_the_note_without_the_spaces_around_it(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': '  Please send your transcript. '},
    )

    assert response.status_code == 201, response.text
    request_row = _fetch_latest_history_row(client, route_db_session, application)
    assert request_row.updated == {
        'status': 'info_requested',
        'request_note': 'Please send your transcript.',
    }


def test_asking_for_information_emits_the_event_that_emails_the_pa(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.'},
    )

    assert response.status_code == 201, response.text
    assert _fetch_application_event_types(client, route_db_session, application) == [
        EventType.APPLICATION_INFO_REQUESTED
    ]


def test_a_pa_reads_the_state_s_note_and_the_day_to_answer_by_on_their_application(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_submitted_application(client, route_db_session, days_ago=6)
    received_on = application.opened_at.date()
    pa = _run_on_app_event_loop(
        client, lambda: route_db_session.get_one(User, practitioner.user_id)
    )
    _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.'},
    )

    response = client.get(
        f'/api/me/applications/{application.public_id}', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 200, response.text
    shown = response.json()['data']
    assert (shown['status'], shown['request_note'], shown['resubmit_by']) == (
        'info_requested',
        'Please send your transcript.',
        (received_on + timedelta(days=_RESUBMIT_WITHIN_DAYS)).isoformat(),
    )


def test_asking_for_information_while_the_application_waits_on_the_pa_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    _ask_for_information(client, route_db_session, application)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'One more thing.'}
    )

    assert response.status_code == 409
    assert response.json() == _ALREADY_WAITING_ON_THE_PA_REFUSAL
    request_row = _fetch_latest_history_row(client, route_db_session, application)
    assert request_row.updated['request_note'] == 'Please send your transcript.'


def test_staff_without_the_write_permission_asking_for_information_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    ks_staff_with_read_private_only = _make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    )

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_with_read_private_only,
        application,
        {'note': 'Please send your transcript.'},
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}
    assert _fetch_application_event_types(client, route_db_session, application) == []


def test_asking_for_information_on_another_state_s_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_submitted_application(
        client, route_db_session, days_ago=6, sql_state_code='OK'
    )

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        oklahoma_application,
        {'note': 'Please send your transcript.'},
    )

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION
    assert _fetch_application_event_types(client, route_db_session, oklahoma_application) == []


@pytest.mark.parametrize(
    ('body', 'problem'),
    [
        pytest.param({}, 'body.note: Field required', id='note_left_out'),
        pytest.param(
            {'note': '   '}, 'body.note: String should have at least 1 character', id='blank_note'
        ),
        pytest.param(
            {'note': 'x' * 4001},
            'body.note: String should have at most 4000 characters',
            id='note_of_4001_characters',
        ),
        pytest.param(
            {'note': 'Please send your transcript.', 'resubmit_by': '2027-01-01'},
            'body.resubmit_by: Extra inputs are not permitted',
            id='a_field_the_route_does_not_take',
        ),
    ],
)
def test_asking_for_information_with_a_body_that_is_not_one_note_of_1_to_4000_characters_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review, body, problem
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, body
    )

    assert response.status_code == 422
    assert response.json() == {'code': 'VALIDATION_ERROR', 'details': [problem]}


def test_asking_for_information_with_a_note_of_4000_characters_returns_201(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'x' * 4000}
    )

    assert response.status_code == 201, response.text


def test_a_request_made_through_the_route_is_shown_with_the_pa_s_reply_once_they_resubmit(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    asked = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.'},
    )
    # The route changed the application in its own session, so this one reads it again before changing it.
    _run_on_app_event_loop(client, lambda: route_db_session.refresh(application))
    replied_at = _resubmit_with_reply(
        client, route_db_session, application, 'My transcript is attached.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert (case['status'], case['may_review'], case['information_requests']) == (
        'submitted',
        True,
        [
            {
                'requested_at': asked.json()['data']['requested_at'],
                'asked_by': 'Test User',
                'asked_by_caller': True,
                'note': 'Please send your transcript.',
                'replied_at': replied_at,
                'reply': 'My transcript is attached.',
                'documents': [],
            }
        ],
    )


def _store_lookup(
    client,
    session,
    application: ParticipationApplication,
    provider: LookupProvider,
    outcome: LookupOutcome,
    result: dict[str, Any] | None = None,
) -> str:
    """Store an answer from ``provider`` about ``application`` as the Worker does after a submission, and return when it was fetched."""

    async def _record_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        event = await emit_event(session, ctx, EventType.APPLICATION_SUBMITTED, application)
        lookup = await record_lookup(
            session,
            ctx,
            application,
            event,
            provider,
            outcome,
            result=result,
            raw_response={'kept': 'and never returned'} if result else None,
        )
        return _to_json_time(lookup.fetched_at)

    return _run_on_app_event_loop(client, _record_as_system_user)


def _build_nccpa_result(last_name: str) -> dict[str, Any]:
    """Build what the Worker stores for a certified PA whose last name NCCPA has as ``last_name``."""
    return {
        'certification_status': 'Certified',
        'certification_date': '2015-09-01',
        'expiration_date': '2027-12-31',
        'first_name': 'Jordan',
        'last_name': last_name,
    }


@pytest.mark.parametrize(
    ('nccpa_last_name', 'last_name_differs'),
    [
        pytest.param('Sample', False, id='the_same_last_name'),
        pytest.param(' SAMPLE ', False, id='the_same_last_name_in_capitals_with_spaces'),
        pytest.param('Example', True, id='another_last_name'),
    ],
)
def test_reading_an_application_returns_nccpa_s_answer_and_whether_its_last_name_differs(
    client,
    auth_header,
    route_db_session,
    ks_staff_who_may_review,
    nccpa_last_name,
    last_name_differs,
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    fetched_at = _store_lookup(
        client,
        route_db_session,
        application,
        LookupProvider.NCCPA,
        LookupOutcome.FOUND,
        _build_nccpa_result(nccpa_last_name),
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        certification={
            'outcome': 'found',
            'fetched_at': fetched_at,
            'status': 'Certified',
            'certified_on': '2015-09-01',
            'expires_on': '2027-12-31',
            'last_name_differs': last_name_differs,
        },
    )


@pytest.mark.parametrize('outcome', [LookupOutcome.NO_MATCH, LookupOutcome.FAILED])
def test_reading_an_application_nccpa_gave_no_answer_for_returns_the_outcome_alone(
    client, auth_header, route_db_session, ks_staff_who_may_review, outcome
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    fetched_at = _store_lookup(client, route_db_session, application, LookupProvider.NCCPA, outcome)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        certification={
            'outcome': outcome,
            'fetched_at': fetched_at,
            'status': None,
            'certified_on': None,
            'expires_on': None,
            'last_name_differs': False,
        },
    )


def test_reading_an_application_returns_nccpa_s_newest_answer(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    _store_lookup(client, route_db_session, application, LookupProvider.NCCPA, LookupOutcome.FAILED)
    _store_lookup(
        client,
        route_db_session,
        application,
        LookupProvider.NCCPA,
        LookupOutcome.FOUND,
        _build_nccpa_result('Sample'),
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['certification']['outcome'] == 'found'


_FSMB_REPORT_MADE_AT = '2026-10-01T12:00:00+00:00'


def _build_fsmb_license(issuer_name: str, license_number: str, expiration_date: str) -> dict:
    """Build one license as the Worker stores it from an FSMB report."""
    return {
        'issuer_name': issuer_name,
        'license_type': 'Full',
        'status': 'Active',
        'license_number': license_number,
        'issue_date': '2021-07-01',
        'expiration_date': expiration_date,
        'report_date': '2026-09-15',
    }


def _read_fsmb_licenses_on_case(
    client, auth_header, session, email: str, fsmb_licenses: list[dict], **application_fields: Any
) -> dict:
    """Store an FSMB report holding ``fsmb_licenses`` for a new Kansas application, and return what the case shows of it.

    The application gives license PA-000123, expiring 2027-06-30, unless ``application_fields`` says otherwise.
    """
    _, application = _make_application_with_full_profile(client, session, **application_fields)
    fetched_at = _store_lookup(
        client,
        session,
        application,
        LookupProvider.FSMB,
        LookupOutcome.FOUND,
        {'as_of': _FSMB_REPORT_MADE_AT, 'licenses': fsmb_licenses},
    )
    fsmb = _read_application_case(client, auth_header, email, application)['license']['fsmb']
    assert (fsmb['outcome'], fsmb['fetched_at'], fsmb['as_of']) == (
        'found',
        fetched_at,
        '2026-10-01T12:00:00Z',
    )
    return fsmb


@pytest.mark.parametrize(
    ('fsmb_number', 'fsmb_expiration_date', 'number_matches', 'expiry_matches'),
    [
        pytest.param('PA-000123', '2027-06-30', True, True, id='the_same_number_and_date'),
        pytest.param(' pa-000123 ', '2027-06-30', True, True, id='the_number_in_small_letters'),
        pytest.param('PA-000123', '2028-06-30', True, False, id='another_date'),
        pytest.param('PA-999999', '2027-06-30', False, True, id='another_number'),
    ],
)
def test_reading_an_application_compares_the_state_s_license_in_fsmb_s_report_with_the_pa_s(
    client,
    auth_header,
    route_db_session,
    ks_staff_who_may_review,
    fsmb_number,
    fsmb_expiration_date,
    number_matches,
    expiry_matches,
):
    fsmb = _read_fsmb_licenses_on_case(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        [_build_fsmb_license('KS', fsmb_number, fsmb_expiration_date)],
    )

    assert fsmb['licenses'] == [
        {
            'license_number': fsmb_number,
            'license_type': 'Full',
            'status': 'Active',
            'issued_on': '2021-07-01',
            'expires_on': fsmb_expiration_date,
            'reported_on': '2026-09-15',
            'number_matches': number_matches,
            'expiry_matches': expiry_matches,
        }
    ]


def test_an_fsmb_license_matches_nothing_when_the_pa_gave_no_number_or_date(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    fsmb = _read_fsmb_licenses_on_case(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
        claimed_license_number=None,
        claimed_license_expires_on=None,
    )

    (license,) = fsmb['licenses']
    assert (license['number_matches'], license['expiry_matches']) == (False, False)


def test_an_fsmb_license_with_no_number_does_not_match_a_pa_who_gave_none(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    fsmb = _read_fsmb_licenses_on_case(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        [{**_build_fsmb_license('KS', 'PA-000123', '2027-06-30'), 'license_number': None}],
        claimed_license_number=None,
    )

    (license,) = fsmb['licenses']
    assert license['number_matches'] is False


def test_reading_an_application_shows_only_the_fsmb_licenses_its_own_state_issued(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """FSMB names the issuer by the state's code in some reports and by its name in others, and leaves it out of some."""
    fsmb = _read_fsmb_licenses_on_case(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        [
            _build_fsmb_license('KS', 'BY-CODE', '2027-06-30'),
            _build_fsmb_license('OK', 'OKLAHOMA-S', '2027-06-30'),
            _build_fsmb_license('Kansas', 'BY-NAME', '2027-06-30'),
            {**_build_fsmb_license('KS', 'NO-ISSUER', '2027-06-30'), 'issuer_name': None},
        ],
    )

    assert [license['license_number'] for license in fsmb['licenses']] == ['BY-CODE', 'BY-NAME']


@pytest.mark.parametrize(
    'outcome',
    [
        LookupOutcome.NO_MATCH,
        LookupOutcome.SEVERAL_MATCHES,
        LookupOutcome.NO_REPORT,
        LookupOutcome.FAILED,
    ],
)
def test_reading_an_application_fsmb_gave_no_report_for_returns_the_outcome_and_no_licenses(
    client, auth_header, route_db_session, ks_staff_who_may_review, outcome
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    fetched_at = _store_lookup(client, route_db_session, application, LookupProvider.FSMB, outcome)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        license={
            **_LICENSE_NOT_ON_RECORD,
            'fsmb': {'outcome': outcome, 'fetched_at': fetched_at, 'as_of': None, 'licenses': []},
        },
    )


_PROFILE_FIELD_GROUPS = ('identity', 'residence', 'contact', 'education', 'certification')


def _get_today(client, session) -> date:
    return _run_on_app_event_loop(client, lambda: get_compact_today(session))


def _build_decision(client, session, decision: str = 'eligible', **fields: Any) -> dict[str, Any]:
    """Build a decision a state may send: a background check completed yesterday, and a reason when the decision is not eligible."""
    body: dict[str, Any] = {
        'decision': decision,
        'background_check_completed_on': (
            _get_today(client, session) - timedelta(days=1)
        ).isoformat(),
        'checked_license_and_requirements': True,
    }
    if decision == 'not_eligible':
        body['denial_reason_code'] = 'nccpa_not_current'
    return {**body, **fields}


def _post_decision(
    client, auth_header, email: str, application: ParticipationApplication, body: dict[str, Any]
):
    return client.post(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}/decision',
        json=body,
        headers=auth_header(email),
    )


def _make_application_with_kansas_license_on_record(
    client, session
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Alex Sample's application giving license PA-000123, and Kansas's record of that license, linked to nobody yet."""
    practitioner, application = _make_application_with_full_profile(client, session)
    _run_on_app_event_loop(
        client,
        lambda: make_qualifying_license(
            session,
            practitioner,
            practitioner_id=None,
            state_code='KS',
            license_number='PA-000123',
            expires_on=date(2027, 6, 30),
        ),
    )
    return practitioner, application


def _fetch_kansas_license(client, session) -> QualifyingLicense | None:
    """Return Kansas's record of license PA-000123 as the database now has it, or None."""

    async def _fetch() -> QualifyingLicense | None:
        statement = select(QualifyingLicense).where(
            col(QualifyingLicense.state_code) == 'KS',
            col(QualifyingLicense.license_number) == 'PA-000123',
        )
        license = (await session.scalars(statement)).one_or_none()
        if license is not None:
            await session.refresh(license)
        return license

    return _run_on_app_event_loop(client, _fetch)


def _refresh_from_database[T](client, session, record: T) -> T:
    """Read ``record`` again, because the route changed it in its own session."""
    _run_on_app_event_loop(client, lambda: session.refresh(record))
    return record


def _fetch_user_id(client, session, email: str) -> int:
    async def _fetch() -> int:
        return (await session.scalars(select(User.id).where(col(User.email) == email))).one()

    return _run_on_app_event_loop(client, _fetch)


def test_finding_a_pa_eligible_returns_the_application_as_eligible(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_kansas_license_on_record(
        client, route_db_session
    )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, application)
    assert response.json() == {
        'data': _build_expected_row(
            practitioner,
            application,
            status='eligible',
            age_days=6,
            decided_at=_to_json_time(application.decided_at),
        )
    }


def test_finding_a_pa_eligible_stores_the_decision_and_links_and_verifies_the_state_s_license(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_kansas_license_on_record(
        client, route_db_session
    )
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)
    decision = _build_decision(client, route_db_session)

    response = _post_decision(client, auth_header, ks_staff_who_may_review, application, decision)

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, application)
    license = _fetch_kansas_license(client, route_db_session)
    decided_at = application.decided_at
    assert application.model_dump(
        include={
            'status',
            'qualifying_license_id',
            'cbc_completed_on',
            'decided_by',
            'license_verified_at',
            'license_verified_by',
            'denial_reason_code',
        }
    ) == {
        'status': 'eligible',
        'qualifying_license_id': license.id,
        'cbc_completed_on': date.fromisoformat(decision['background_check_completed_on']),
        'decided_by': staff_id,
        'license_verified_at': decided_at,
        'license_verified_by': staff_id,
        'denial_reason_code': None,
    }
    assert (license.practitioner_id, license.verified_by, license.verified_at, license.source) == (
        practitioner.id,
        staff_id,
        decided_at,
        'manual',
    )


def test_finding_a_pa_eligible_marks_their_profile_verified_by_the_state_and_makes_it_their_state(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_kansas_license_on_record(
        client, route_db_session
    )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, application)
    _refresh_from_database(client, route_db_session, practitioner)
    assert practitioner.current_sql_state_code == 'KS'
    assert {
        group: (
            getattr(practitioner, f'{group}_verified_by_state'),
            getattr(practitioner, f'{group}_verified_at'),
        )
        for group in _PROFILE_FIELD_GROUPS
    } == dict.fromkeys(_PROFILE_FIELD_GROUPS, ('KS', application.decided_at))


def test_finding_a_pa_eligible_emits_the_event_that_emails_the_pa_and_the_commission(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    assert _fetch_application_event_types(client, route_db_session, application) == [
        EventType.APPLICATION_ELIGIBLE
    ]


def test_finding_a_pa_eligible_from_a_license_fsmb_reported_records_it_as_the_state_s(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    _store_lookup(
        client,
        route_db_session,
        application,
        LookupProvider.FSMB,
        LookupOutcome.FOUND,
        {
            'as_of': _FSMB_REPORT_MADE_AT,
            'licenses': [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
        },
    )
    # Nothing from FSMB is the state's record until the state finds the PA eligible.
    assert _fetch_kansas_license(client, route_db_session) is None

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    license = _fetch_kansas_license(client, route_db_session)
    assert license.model_dump(
        include={
            'practitioner_id',
            'source',
            'state_reported_status',
            'status_effective_on',
            'is_unrestricted',
            'issued_on',
            'expires_on',
        }
    ) == {
        'practitioner_id': practitioner.id,
        'source': 'fsmb',
        'state_reported_status': 'active',
        'status_effective_on': _get_today(client, route_db_session),
        'is_unrestricted': True,
        'issued_on': date(2021, 7, 1),
        'expires_on': date(2027, 6, 30),
    }


@pytest.mark.parametrize(
    'fsmb_licenses',
    [
        pytest.param(None, id='fsmb_was_not_asked'),
        pytest.param(
            [_build_fsmb_license('KS', 'PA-999999', '2027-06-30')], id='fsmb_has_another_number'
        ),
        pytest.param(
            [_build_fsmb_license('OK', 'PA-000123', '2027-06-30')],
            id='fsmb_has_it_in_another_state',
        ),
    ],
)
def test_finding_a_pa_eligible_with_no_license_on_record_returns_409_and_saves_nothing(
    client, auth_header, route_db_session, ks_staff_who_may_review, fsmb_licenses
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    if fsmb_licenses is not None:
        _store_lookup(
            client,
            route_db_session,
            application,
            LookupProvider.FSMB,
            LookupOutcome.FOUND,
            {'as_of': _FSMB_REPORT_MADE_AT, 'licenses': fsmb_licenses},
        )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'LICENSE_NOT_ON_RECORD',
        'details': ['Neither the state nor FSMB has a license under the number the PA gave'],
    }
    assert _refresh_from_database(client, route_db_session, application).status == 'submitted'


def test_finding_a_pa_who_gave_no_license_number_eligible_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=None
    )
    _store_lookup(
        client,
        route_db_session,
        application,
        LookupProvider.FSMB,
        LookupOutcome.FOUND,
        {
            'as_of': _FSMB_REPORT_MADE_AT,
            'licenses': [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
        },
    )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert (response.status_code, response.json()['code']) == (409, 'LICENSE_NOT_ON_RECORD')


def test_finding_a_pa_eligible_with_a_license_linked_to_another_pa_returns_409_and_saves_nothing(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)

    async def _insert_another_pa_s_license() -> None:
        another_pa = await make_practitioner(route_db_session)
        await make_qualifying_license(
            route_db_session, another_pa, state_code='KS', license_number='PA-000123'
        )

    _run_on_app_event_loop(client, _insert_another_pa_s_license)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'LINKED_TO_ANOTHER_PA',
        'details': ['This license is linked to another PA; check who it belongs to'],
    }
    assert _refresh_from_database(client, route_db_session, application).status == 'submitted'


def test_finding_a_pa_not_eligible_stores_the_reason_and_leaves_their_profile_unverified(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, application)
    _refresh_from_database(client, route_db_session, practitioner)
    assert application.model_dump(
        include={'status', 'denial_reason_code', 'decided_by', 'qualifying_license_id'}
    ) == {
        'status': 'denied',
        'denial_reason_code': 'nccpa_not_current',
        'decided_by': staff_id,
        'qualifying_license_id': None,
    }
    assert (practitioner.current_sql_state_code, practitioner.identity_verified_by_state) == (
        None,
        None,
    )
    assert _fetch_application_event_types(client, route_db_session, application) == [
        EventType.APPLICATION_DENIED
    ]


@pytest.mark.parametrize(
    ('changes', 'problem'),
    [
        pytest.param(
            {'checked_license_and_requirements': False},
            'body.checked_license_and_requirements: Input should be True',
            id='the_check_not_ticked',
        ),
        pytest.param(
            {'decision': 'not_eligible'},
            'body: Value error, denial_reason_code is given with not_eligible, and only then',
            id='not_eligible_without_a_reason',
        ),
        pytest.param(
            {'denial_reason_code': 'nccpa_not_current'},
            'body: Value error, denial_reason_code is given with not_eligible, and only then',
            id='eligible_with_a_reason',
        ),
        pytest.param(
            {'decision': 'not_eligible', 'denial_reason_code': 'eligibility_other'},
            'body.denial_reason_code: Not a reason to choose from',
            id='the_reason_other',
        ),
        pytest.param(
            {'decision': 'not_eligible', 'denial_reason_code': 'fee_not_paid'},
            'body.denial_reason_code: Not a reason to choose from',
            id='a_reason_for_something_else',
        ),
        pytest.param(
            {'background_check_results': 'clear'},
            'body.background_check_results: Extra inputs are not permitted',
            id='a_field_the_route_does_not_take',
        ),
    ],
)
def test_a_decision_that_is_not_complete_and_consistent_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review, changes, problem
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {**_build_decision(client, route_db_session), **changes},
    )

    assert response.status_code == 422
    assert response.json() == {'code': 'VALIDATION_ERROR', 'details': [problem]}


def test_a_background_check_completed_today_is_accepted(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    today = _get_today(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, background_check_completed_on=today.isoformat()),
    )

    assert response.status_code == 200, response.text


def test_a_background_check_completed_tomorrow_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    tomorrow = _get_today(client, route_db_session) + timedelta(days=1)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(
            client, route_db_session, background_check_completed_on=tomorrow.isoformat()
        ),
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.background_check_completed_on: The date cannot be in the future'],
    }


def test_deciding_an_application_that_waits_on_the_pa_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    _ask_for_information(client, route_db_session, application)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is info_requested cannot be decided'],
    }


def test_deciding_an_application_a_second_time_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    not_eligible = _build_decision(client, route_db_session, 'not_eligible')
    first = _post_decision(client, auth_header, ks_staff_who_may_review, application, not_eligible)
    assert first.status_code == 200, first.text

    second = _post_decision(client, auth_header, ks_staff_who_may_review, application, not_eligible)

    assert second.status_code == 409
    assert second.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is denied cannot be decided'],
    }


def test_staff_without_the_write_permission_recording_a_decision_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    ks_staff_with_read_private_only = _make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_with_read_private_only,
        application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}


def test_recording_a_decision_on_another_state_s_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_application_with_full_profile(
        client, route_db_session, sql_state_code='OK'
    )

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        oklahoma_application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION


def _upload_state_document(
    client, session, uploader_email: str, state_code: str = 'KS', scan_status: str = 'clean'
) -> Document:
    """Insert a PDF that ``uploader_email`` uploaded for ``state_code`` and has attached to nothing."""

    async def _insert_document() -> Document:
        uploader_id = (
            await session.scalars(select(User.id).where(col(User.email) == uploader_email))
        ).one()
        document = Document(
            **{**_TRANSCRIPT_FILE, 'file_name': 'license-check.pdf', 'scan_status': scan_status},
            uploaded_in_state=state_code,
            storage_key=build_storage_key(uuid4()),
            scanned_version_id='v1',
            created_by=uploader_id,
        )
        session.add(document)
        await session.flush()
        return document

    return _run_on_app_event_loop(client, _insert_document)


def _post_decision_with_document(
    client,
    auth_header,
    session,
    email: str,
    application: ParticipationApplication,
    document: Document,
):
    body = _build_decision(client, session, 'not_eligible', document_ids=[str(document.public_id)])
    return _post_decision(client, auth_header, email, application, body)


def test_a_decision_attaches_the_state_s_document_to_the_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    document = _upload_state_document(client, route_db_session, ks_staff_who_may_review)

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, document)
    assert (document.owner_type, document.owner_id) == ('participation_application', application.id)


def test_a_document_attached_to_a_decision_is_seen_by_its_state_and_not_by_another_state_or_the_pa(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    document = _upload_state_document(client, route_db_session, ks_staff_who_may_review)
    _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )
    oklahoma_staff = _make_state_staff_with_grants(client, route_db_session, 'OK', ['read_private'])
    pa = _run_on_app_event_loop(
        client, lambda: route_db_session.get_one(User, practitioner.user_id)
    )

    as_kansas = client.get(
        f'/api/states/KS/documents/{document.public_id}',
        headers=auth_header(ks_staff_who_may_review),
    )
    as_oklahoma = client.get(
        f'/api/states/OK/documents/{document.public_id}', headers=auth_header(oklahoma_staff)
    )
    as_the_pa = client.get(
        f'/api/me/documents/{document.public_id}', headers=pa_auth_header(pa.email)
    )
    the_pa_s_application = client.get(
        f'/api/me/applications/{application.public_id}', headers=pa_auth_header(pa.email)
    )

    assert (as_kansas.status_code, as_oklahoma.status_code, as_the_pa.status_code) == (
        200,
        404,
        404,
    )
    assert the_pa_s_application.json()['data']['documents'] == []


@pytest.mark.parametrize(
    'document_fields',
    [
        pytest.param({'uploader': 'another_kansas_user'}, id='someone_else_s_upload'),
        pytest.param({'state_code': 'OK'}, id='mine_but_uploaded_for_another_state'),
    ],
)
def test_a_decision_with_a_document_that_is_not_the_caller_s_own_upload_for_the_state_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review, document_fields
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    uploader = ks_staff_who_may_review
    if document_fields.get('uploader') == 'another_kansas_user':
        uploader = _make_state_staff_with_grants(client, route_db_session, 'KS', ['write'])
    document = _upload_state_document(
        client, route_db_session, uploader, document_fields.get('state_code', 'KS')
    )

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_a_decision_with_a_document_already_attached_to_an_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, decided_application = _make_application_with_full_profile(client, route_db_session)
    document = _upload_state_document(client, route_db_session, ks_staff_who_may_review)
    _post_decision_with_document(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        decided_application,
        document,
    )
    _, application = _make_submitted_application(client, route_db_session, days_ago=1)

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_a_decision_with_a_document_whose_malware_scan_is_not_finished_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    document = _upload_state_document(
        client, route_db_session, ks_staff_who_may_review, scan_status='pending'
    )

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['license-check.pdf']}


def test_an_application_with_the_license_in_the_state_s_records_may_be_found_eligible(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert (case['may_review'], case['may_find_eligible']) == (True, True)


def test_an_application_with_the_license_in_fsmb_s_report_alone_may_be_found_eligible(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    _store_lookup(
        client,
        route_db_session,
        application,
        LookupProvider.FSMB,
        LookupOutcome.FOUND,
        {
            'as_of': _FSMB_REPORT_MADE_AT,
            'licenses': [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
        },
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert (case['may_review'], case['may_find_eligible']) == (True, True)


def test_an_application_waiting_on_the_pa_may_not_be_found_eligible_though_its_license_is_on_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    _ask_for_information(client, route_db_session, application)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert (case['may_review'], case['may_find_eligible']) == (False, False)


_PA_STILL_HAS_TIME_REFUSAL = {
    'code': 'INVALID_TRANSITION',
    'details': ['The PA still has time to send what the state asked for'],
}


def _post_withdrawal(client, auth_header, email: str, application: ParticipationApplication):
    return client.post(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}/withdraw',
        headers=auth_header(email),
    )


def _make_unanswered_application(
    client, session, *, days_ago: int, **overrides: Any
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert Jordan Sample's application, received ``days_ago`` days ago, whose request for information Jordan has not answered."""
    practitioner, application = _make_submitted_application(
        client, session, days_ago=days_ago, **overrides
    )
    _ask_for_information(client, session, application)
    return practitioner, application


def test_withdrawing_an_application_unanswered_after_60_days_returns_it_withdrawn(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_unanswered_application(client, route_db_session, days_ago=61)

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 200, response.text
    _refresh_from_database(client, route_db_session, application)
    assert response.json() == {
        'data': _build_expected_row(
            practitioner,
            application,
            status='withdrawn',
            age_days=61,
            withdrawn_at=_to_json_time(application.withdrawn_at),
        )
    }


def test_withdrawing_an_application_records_the_staff_member_who_withdrew_it(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=61)

    _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    row = _fetch_latest_history_row(client, route_db_session, application)
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)
    assert (row.updated['status'], row.changed_by) == ('withdrawn', staff_id)


def test_withdrawing_an_application_emits_the_event_that_emails_the_pa(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=61)

    _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert _fetch_application_event_types(client, route_db_session, application) == [
        EventType.APPLICATION_INFO_REQUESTED,
        EventType.APPLICATION_WITHDRAWN,
    ]


def test_withdrawing_an_application_on_the_last_day_to_answer_returns_409_and_leaves_it_open(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=60)

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 409
    assert response.json() == _PA_STILL_HAS_TIME_REFUSAL
    _refresh_from_database(client, route_db_session, application)
    assert (application.status, application.withdrawn_at) == ('info_requested', None)


@pytest.mark.parametrize(
    ('eastern_time', 'expected_status'),
    [
        pytest.param('2026-12-13 23:59:59', 409, id='one_second_before_the_last_day_ends'),
        pytest.param('2026-12-14 00:00:00', 200, id='as_the_next_day_begins'),
    ],
)
def test_an_application_can_be_withdrawn_only_after_midnight_in_the_compact_s_time_zone_ends_the_last_day(
    client,
    auth_header,
    route_db_session,
    ks_staff_who_may_review,
    monkeypatch,
    eastern_time,
    expected_status,
):
    """Received on October 14, the application must be answered by December 13. The clocks go back on November 1."""
    _, application = _make_unanswered_application(
        client, route_db_session, days_ago=0, opened_at=datetime(2026, 10, 14, 17, tzinfo=UTC)
    )
    now = datetime.fromisoformat(eastern_time).replace(tzinfo=ZoneInfo('America/New_York'))

    async def _get_day_of_now(_session) -> date:
        return compact_date_at(now, ZoneInfo('America/New_York'))

    monkeypatch.setattr(application_review_actions, 'get_compact_today', _get_day_of_now)

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == expected_status, response.text


def test_withdrawing_an_application_that_waits_on_the_state_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=61)

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is submitted is not waiting on the PA'],
    }


def test_withdrawing_an_application_the_pa_answered_after_the_last_day_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=70)
    _resubmit_with_reply(client, route_db_session, application, 'My transcript is attached.')

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is submitted is not waiting on the PA'],
    }
    _refresh_from_database(client, route_db_session, application)
    assert application.status == 'submitted'


def test_withdrawing_an_application_a_second_time_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=61)
    _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 409
    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': ['An application that is withdrawn is not waiting on the PA'],
    }


def test_staff_without_the_write_permission_withdrawing_an_application_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=61)
    reader = _make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private'])

    response = _post_withdrawal(client, auth_header, reader, application)

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}
    assert _refresh_from_database(client, route_db_session, application).status == 'info_requested'


def test_withdrawing_another_state_s_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(
        client, route_db_session, days_ago=61, sql_state_code='OK'
    )

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION
    assert _refresh_from_database(client, route_db_session, application).status == 'info_requested'


@pytest.mark.parametrize(
    ('days_ago', 'grants', 'may_withdraw'),
    [
        pytest.param(60, ['read_private', 'write'], False, id='on_the_last_day'),
        pytest.param(61, ['read_private', 'write'], True, id='the_day_after'),
        pytest.param(61, ['read_private'], False, id='the_day_after_without_write'),
    ],
)
def test_an_unanswered_application_says_whether_the_reader_may_withdraw_it(
    client, auth_header, route_db_session, days_ago, grants, may_withdraw
):
    _, application = _make_unanswered_application(client, route_db_session, days_ago=days_ago)
    reader = _make_state_staff_with_grants(client, route_db_session, 'KS', grants)

    case = _read_application_case(client, auth_header, reader, application)

    assert case['may_withdraw'] is may_withdraw


def test_a_request_names_the_colleague_who_asked_and_says_when_the_reader_asked(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    colleague = _make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private'])
    _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'Send page 2.'}
    )

    as_asker = _read_application_case(client, auth_header, ks_staff_who_may_review, application)
    as_colleague = _read_application_case(client, auth_header, colleague, application)

    assert [
        (
            case['information_requests'][0]['asked_by'],
            case['information_requests'][0]['asked_by_caller'],
        )
        for case in (as_asker, as_colleague)
    ] == [('Test User', True), ('Test User', False)]
