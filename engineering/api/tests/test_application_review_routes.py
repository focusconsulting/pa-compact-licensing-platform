"""A state's staff list the applications naming their state, read one, ask the PA for information, and record a decision.

Reading one application returns its "case": the application's row in the lists, plus everything
the state's staff review it with.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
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
from licensing_api.repo.credential_lookup import (
    LookupOutcome,
    LookupProvider,
    record_credential_lookup,
)
from licensing_api.repo.document import Document, DocumentOwnerType, build_storage_key
from licensing_api.repo.domain_event import EventType, emit_event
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
from tests.route_helpers import (
    fetch_event_types_about_records_on_app_event_loop,
    format_time_as_json,
    make_state_staff_with_grants,
    refresh_from_database,
    run_on_app_event_loop,
)
from tests.state_staff_review_helpers import (
    EXPECTED_PERSONAL_INFORMATION,
    PA_PROFILE_FIELDS,
    build_expected_state_document,
    insert_unattached_state_document,
    make_kansas_license_on_record,
)

_KANSAS_APPLICATIONS_ENDPOINT = '/api/states/KS/applications'
_FIRST_PAGE_OF_ONE = {'number': 1, 'size': 25, 'total': 1}
_FIRST_PAGE_OF_TWO = {'number': 1, 'size': 25, 'total': 2}
_NO_APPLICATIONS = {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}}
# The days a PA has to answer a request for information, counted from the day the state received the application.
_RESUBMIT_WITHIN_DAYS = 60
# How long ago Kansas received the application that ``_make_application_with_full_profile`` inserts.
_RECEIVED_DAYS_AGO = 6


@pytest.fixture
def ks_state_staff(client, route_db_session) -> str:
    """Return the email of a Kansas staff user with no grants: the role alone lets them read the lists."""
    return make_state_staff_with_grants(client, route_db_session, 'KS', []).email


async def _get_time_received_days_ago(session, days: int) -> datetime:
    """Return 17:00 UTC on the day ``days`` days before today.

    17:00 UTC falls on the same calendar day in the reference time zone (the US time zone stored
    in ``compact_settings``, which decides what day an instant falls on), so an age in days is exact.
    """
    today = await get_compact_today(session)
    return datetime.combine(today - timedelta(days=days), time(17), tzinfo=UTC)


def _get_compact_today(client, session) -> date:
    """Return today's date in the reference time zone."""
    return run_on_app_event_loop(client, lambda: get_compact_today(session))


def _make_submitted_application(
    client, session, *, days_ago: int, **overrides: Any
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert a PA named Jordan Sample and their application, which Kansas received ``days_ago`` days ago.

    ``overrides`` replace the application's columns.
    """

    async def _insert_practitioner_and_application() -> tuple[
        Practitioner, ParticipationApplication
    ]:
        practitioner = await make_practitioner(
            session, legal_first_name='Jordan', legal_last_name='Sample'
        )
        fields: dict[str, Any] = {
            'qualifying_license_state_code': 'KS',
            'status': ApplicationStatus.SUBMITTED,
            'opened_at': await _get_time_received_days_ago(session, days_ago),
        }
        fields.update(overrides)
        return practitioner, await make_application(session, practitioner, **fields)

    return run_on_app_event_loop(client, _insert_practitioner_and_application)


def _ask_for_information(
    client,
    session,
    application: ParticipationApplication,
    request_note: str = 'Please send your transcript.',
) -> str:
    """Move ``application`` to waiting on the PA, as the system user, and return when the request took effect."""

    async def _request_information_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note=request_note,
        )
        request = _require_value(
            await get_latest_information_request(session, _require_value(application.id))
        )
        return format_time_as_json(request.took_effect_at)

    return run_on_app_event_loop(client, _request_information_as_system_user)


def _require_value[T](value: T | None) -> T:
    """Return ``value``, failing the test when it is None: a column the test has filled in is still typed as optional."""
    assert value is not None
    return value


def _build_expected_row(
    practitioner: Practitioner, application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the row the lists return for a submitted application, with ``fields`` replacing the values that differ."""
    return {
        'id': str(application.public_id),
        'practitioner_id': str(practitioner.public_id),
        'name': 'Jordan Sample',
        'status': 'submitted',
        'opened_at': format_time_as_json(_require_value(application.opened_at)),
        'requested_at': None,
        'resubmit_by': None,
        'days_left': None,
        'is_incomplete': False,
        'decided_at': None,
        'withdrawn_at': None,
        **fields,
    }


def _list_kansas_applications(client, auth_header, email: str, path: str = '') -> dict:
    """GET Kansas's applications to review as ``email``, or its list at ``path`` when given, and return the response body."""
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


def test_listing_applications_to_review_leaves_out_a_draft(
    client, auth_header, route_db_session, ks_state_staff
):
    async def _insert_draft() -> None:
        await make_application(
            route_db_session,
            await make_practitioner(route_db_session),
            status=ApplicationStatus.DRAFT,
            qualifying_license_state_code='KS',
        )

    run_on_app_event_loop(client, _insert_draft)

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == _NO_APPLICATIONS


def test_listing_applications_to_review_leaves_out_one_kansas_found_eligible(
    client, auth_header, route_db_session, ks_state_staff
):
    async def _insert_eligible_application() -> None:
        await make_eligible_application(
            route_db_session,
            await make_practitioner(route_db_session),
            qualifying_license_state_code='KS',
        )

    run_on_app_event_loop(client, _insert_eligible_application)

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == _NO_APPLICATIONS


def test_listing_applications_to_review_leaves_out_one_the_pa_withdrew(
    client, auth_header, route_db_session, ks_state_staff
):
    _make_submitted_application(
        client,
        route_db_session,
        days_ago=3,
        status=ApplicationStatus.WITHDRAWN,
        withdrawn_at=datetime(2026, 6, 1, tzinfo=UTC),
    )

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == _NO_APPLICATIONS


def test_listing_applications_to_review_leaves_out_one_submitted_to_another_state(
    client, auth_header, route_db_session, ks_state_staff
):
    _make_submitted_application(
        client, route_db_session, days_ago=3, qualifying_license_state_code='OK'
    )

    assert _list_kansas_applications(client, auth_header, ks_state_staff) == _NO_APPLICATIONS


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
    received_on = _require_value(application.opened_at).date()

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
        'qualifying_license_state_code': 'KS',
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
    """Build the row the decided list returns for an application from ``_make_application_kansas_decided``."""
    today = _get_compact_today(client, session)
    return _build_expected_row(
        practitioner,
        application,
        status=str(application.status),
        age_days=(today - _require_value(application.opened_at).date()).days,
        decided_at=format_time_as_json(_require_value(application.decided_at)),
    )


def test_listing_decided_applications_puts_the_newest_decision_first(
    client, auth_header, route_db_session, ks_state_staff
):
    eligible = run_on_app_event_loop(
        client,
        lambda: _make_application_kansas_decided(
            route_db_session, ApplicationStatus.ELIGIBLE, datetime(2026, 6, 2, tzinfo=UTC)
        ),
    )
    not_eligible = run_on_app_event_loop(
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
            qualifying_license_state_code='KS',
            status=ApplicationStatus.WITHDRAWN,
            opened_at=datetime(2026, 6, 1, 17, tzinfo=UTC),
            withdrawn_at=datetime(2026, 6, 5, tzinfo=UTC),
        )

    def _insert_denied(day: int) -> tuple[Practitioner, ParticipationApplication]:
        return run_on_app_event_loop(
            client,
            lambda: _make_application_kansas_decided(
                session, ApplicationStatus.DENIED, datetime(2026, 6, day, tzinfo=UTC)
            ),
        )

    first, withdrawn, last = (
        _insert_denied(2),
        run_on_app_event_loop(client, _insert_withdrawn),
        _insert_denied(9),
    )
    today = run_on_app_event_loop(client, lambda: get_compact_today(session))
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

    assert (
        _list_kansas_applications(client, auth_header, ks_state_staff, '/decided')
        == _NO_APPLICATIONS
    )


def test_staff_of_another_state_listing_kansas_applications_returns_403(
    client, auth_header, route_db_session
):
    ok_state_staff = make_state_staff_with_grants(client, route_db_session, 'OK', []).email

    response = client.get(_KANSAS_APPLICATIONS_ENDPOINT, headers=auth_header(ok_state_staff))

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to KS']}


def test_a_pa_listing_kansas_applications_returns_403(client, pa_auth_header, route_db_session):
    pa = run_on_app_event_loop(client, lambda: make_user(route_db_session, role='licensee'))

    response = client.get(_KANSAS_APPLICATIONS_ENDPOINT, headers=pa_auth_header(pa.email))

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to KS']}


_NO_SUCH_APPLICATION = {'code': 'NOT_FOUND', 'details': ['No such application in this state']}
# What the case shows of the license when the PA gave number PA-000123, expiring 2027-06-30, and
# neither Kansas nor FSMB has a record of it.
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
    """Return the email of a Kansas staff user who may read private fields and record decisions."""
    return make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private', 'write']
    ).email


def _make_application_with_full_profile(
    client, session, **application_fields: Any
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert a PA with every field in ``PA_PROFILE_FIELDS``, and their application, which Kansas received ``_RECEIVED_DAYS_AGO`` days ago.

    The application gives license PA-000123, expiring 2027-06-30, unless ``application_fields`` says otherwise.
    """

    async def _insert_practitioner_and_application() -> tuple[
        Practitioner, ParticipationApplication
    ]:
        practitioner = await make_practitioner(session, **PA_PROFILE_FIELDS)
        fields: dict[str, Any] = {
            'qualifying_license_state_code': 'KS',
            'status': ApplicationStatus.SUBMITTED,
            'opened_at': await _get_time_received_days_ago(session, _RECEIVED_DAYS_AGO),
            'claimed_license_number': 'PA-000123',
            'claimed_license_expires_on': date(2027, 6, 30),
            'sworn_name': 'Jordan Alex Sample',
            **application_fields,
        }
        return practitioner, await make_application(session, practitioner, **fields)

    return run_on_app_event_loop(client, _insert_practitioner_and_application)


def _build_expected_case(
    practitioner: Practitioner, application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build the case of an application from ``_make_application_with_full_profile`` whose license is not in Kansas's records, with ``fields`` replacing the values that differ."""
    return {
        **_build_expected_row(practitioner, application, age_days=_RECEIVED_DAYS_AGO),
        'license': _LICENSE_NOT_ON_RECORD,
        'personal': EXPECTED_PERSONAL_INFORMATION,
        'certification': None,
        'statements': [],
        'sworn_name': 'Jordan Alex Sample',
        'sworn_at': format_time_as_json(_require_value(application.sworn_at)),
        'information_requests': [],
        'earlier_denial': None,
        'answer_by_if_asked': (
            _require_value(application.opened_at).date() + timedelta(days=_RESUBMIT_WITHIN_DAYS)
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
    """GET one Kansas application as ``email``, and return its case: the ``data`` of the response."""
    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}', headers=auth_header(email)
    )
    assert response.status_code == 200, response.text
    return response.json()['data']


def test_reading_an_application_returns_the_whole_case(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(practitioner, application)


def test_a_license_in_the_states_records_with_the_same_number_and_date_matches_on_both(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client, route_db_session, practitioner, 'PA-000123', expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
    }


def test_a_license_number_typed_in_small_letters_with_spaces_still_finds_the_states_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number=' pa-000123 ',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client, route_db_session, practitioner, 'PA-000123', expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {
        'claimed_number': ' pa-000123 ',
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
    }


def test_a_license_expiring_on_a_different_date_than_the_pa_gave_matches_on_number_only(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client, route_db_session, practitioner, 'PA-000123', expires_on=date(2028, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': False,
    }


def test_a_license_in_the_states_records_linked_to_no_pa_matches_the_license_the_pa_gave(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {
        'on_record': on_record,
        'number_matches': True,
        'expiry_matches': True,
    }


def test_a_license_in_the_states_records_linked_to_another_pa_matches_on_neither_and_is_flagged(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    another_pa = run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))
    on_record = make_kansas_license_on_record(
        client, route_db_session, another_pa, 'PA-000123', expires_on=date(2027, 6, 30)
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {
        'on_record': on_record,
        'number_matches': False,
        'expiry_matches': False,
        'on_record_belongs_to_another_pa': True,
    }


def test_an_application_that_gave_no_license_number_shows_no_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=None
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license'] == _LICENSE_NOT_ON_RECORD | {'claimed_number': None}


def test_reading_an_application_lists_the_pas_other_names_and_leaves_out_one_they_removed(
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
                    practitioner_id=_require_value(practitioner.id),
                    first_name='Jordan',
                    last_name=last_name,
                    removed_at=removed_at,
                    created_by=system_id,
                )
            )
        await route_db_session.flush()

    run_on_app_event_loop(client, _insert_one_current_and_one_removed_name)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        personal=EXPECTED_PERSONAL_INFORMATION | {'other_names': ['Jordan Example']},
    )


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
                participation_application_id=_require_value(application.id),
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
                'accepted_at': format_time_as_json(_STATEMENTS_ACCEPTED_AT),
            }
        )
    await session.flush()
    return statements


def test_reading_an_application_returns_each_statement_the_pa_agreed_to_with_its_words(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    statements = run_on_app_event_loop(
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

    assert run_on_app_event_loop(client, _fetch_application_read_entries) == [
        ('participation_applications', application.id, ks_staff_who_may_review)
    ]


def test_staff_without_the_read_private_permission_reading_an_application_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    ks_staff_with_write_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['write']
    ).email

    response = client.get(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}',
        headers=auth_header(ks_staff_with_write_only),
    )

    assert response.status_code == 403
    assert response.json() == {
        'code': 'FORBIDDEN',
        'details': ['You need the read_private permission'],
    }


def test_staff_without_the_write_permission_reading_an_application_returns_may_review_false(
    client, auth_header, route_db_session
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    ks_staff_with_read_private_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    ).email

    case = _read_application_case(client, auth_header, ks_staff_with_read_private_only, application)

    assert case == _build_expected_case(practitioner, application, may_review=False)


def test_reading_another_states_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_application_with_full_profile(
        client, route_db_session, qualifying_license_state_code='OK'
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
            'created_at': format_time_as_json(document.created_at),
        }

    return run_on_app_event_loop(client, _insert_document)


def _fetch_latest_history_row(
    client, session, application: ParticipationApplication
) -> ParticipationApplicationHistory:
    """Return the newest row of the application's history: the last change made to it."""

    async def _select_latest_history_row() -> ParticipationApplicationHistory:
        statement = (
            select(ParticipationApplicationHistory)
            .where(col(ParticipationApplicationHistory.entity_id) == application.id)
            .order_by(col(ParticipationApplicationHistory.id).desc())
            .limit(1)
        )
        return (await session.scalars(statement)).one()

    return run_on_app_event_loop(client, _select_latest_history_row)


def _resubmit_with_reply(client, session, application: ParticipationApplication, reply: str) -> str:
    """Move ``application`` back to submitted with the PA's reply, as the system user, and return when the reply took effect."""

    async def _resubmit_as_system_user() -> None:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.SUBMITTED,
            EventType.APPLICATION_RESUBMITTED,
            response_note=reply,
        )

    run_on_app_event_loop(client, _resubmit_as_system_user)
    reply_row = _fetch_latest_history_row(client, session, application)
    return format_time_as_json(reply_row.took_effect_at)


def test_reading_an_application_lists_its_information_requests_newest_first(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    first_asked_at = _ask_for_information(
        client, route_db_session, application, 'Please send your transcript.'
    )
    replied_at = _resubmit_with_reply(
        client, route_db_session, application, 'My transcript is in the post.'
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
            'reply': 'My transcript is in the post.',
            'documents': [],
        },
    ]


def test_reading_an_application_shows_a_reply_with_the_file_the_pa_sent_with_it(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    asked_at = _ask_for_information(
        client, route_db_session, application, 'Please send your transcript.'
    )
    transcript = _attach_document_as_the_pa(client, route_db_session, application)
    replied_at = _resubmit_with_reply(
        client, route_db_session, application, 'My transcript is attached.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['information_requests'] == [
        {
            'requested_at': asked_at,
            'asked_by': None,
            'asked_by_caller': False,
            'note': 'Please send your transcript.',
            'replied_at': replied_at,
            'reply': 'My transcript is attached.',
            'documents': [transcript],
        }
    ]


def _build_expected_case_fields_while_waiting_on_the_pa(
    application: ParticipationApplication, requested_at: str, note: str
) -> dict[str, Any]:
    """Build the fields of a case that differ while the application waits on the PA's answer to one request.

    The application is one from ``_make_application_with_full_profile``; the state asked at
    ``requested_at`` with ``note``.
    """
    received_on = _require_value(application.opened_at).date()
    return {
        'status': 'info_requested',
        'requested_at': requested_at,
        'resubmit_by': (received_on + timedelta(days=_RESUBMIT_WITHIN_DAYS)).isoformat(),
        'days_left': _RESUBMIT_WITHIN_DAYS - _RECEIVED_DAYS_AGO,
        'information_requests': [
            {
                'requested_at': requested_at,
                'asked_by': None,
                'asked_by_caller': False,
                'note': note,
                'replied_at': None,
                'reply': None,
                'documents': [],
            }
        ],
        'may_review': False,
    }


def test_reading_an_application_waiting_on_the_pa_returns_may_review_false(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    requested_at = _ask_for_information(
        client, route_db_session, application, 'Please send your transcript.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        **_build_expected_case_fields_while_waiting_on_the_pa(
            application, requested_at, 'Please send your transcript.'
        ),
    )


def test_a_first_submission_in_an_applications_history_is_not_shown_as_a_reply(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """A reply is a submission that follows a request. The first submission follows none."""
    _, draft = _make_application_with_full_profile(
        client, route_db_session, status=ApplicationStatus.DRAFT, opened_at=None
    )

    async def _submit_as_system_user() -> None:
        received_at = await _get_time_received_days_ago(route_db_session, _RECEIVED_DAYS_AGO)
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

    run_on_app_event_loop(client, _submit_as_system_user)

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, draft)

    assert case['information_requests'] == []


def test_a_pa_applying_again_after_being_found_not_eligible_shows_the_earlier_decision(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    run_on_app_event_loop(
        client,
        lambda: make_application(
            route_db_session,
            practitioner,
            qualifying_license_state_code='KS',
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
    """POST ``body`` as a request for information on ``application``, as ``email``, and return the response."""
    return client.post(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}/information-requests',
        json=body,
        headers=auth_header(email),
    )


def _build_expected_application_as_its_pa_reads_it(
    application: ParticipationApplication, **fields: Any
) -> dict[str, Any]:
    """Build what ``GET /api/me/applications/{id}`` returns to the PA for a submitted Kansas ``application``, with ``fields`` replacing the values that differ."""
    expires_on = application.claimed_license_expires_on
    return {
        'id': str(application.public_id),
        'kind': 'initial',
        'status': 'submitted',
        'qualifying_license_state_code': 'KS',
        'claimed_license_number': application.claimed_license_number,
        'claimed_license_expires_on': expires_on.isoformat() if expires_on else None,
        'opened_at': format_time_as_json(_require_value(application.opened_at)),
        'request_note': None,
        'response_note': None,
        'requested_at': None,
        'resubmit_by': None,
        'response_document': None,
        'withdrawn_at': None,
        'sworn_at': format_time_as_json(_require_value(application.sworn_at)),
        'attestations': [],
        'documents': [],
        **fields,
    }


def test_asking_for_information_returns_201_and_the_application_waiting_on_the_pa(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_submitted_application(client, route_db_session, days_ago=6)
    received_on = _require_value(application.opened_at).date()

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
            requested_at=format_time_as_json(request_row.took_effect_at),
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
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, application
    ) == [EventType.APPLICATION_INFO_REQUESTED]


def test_a_pa_reading_their_application_returns_the_states_note_and_the_day_to_answer_by(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_submitted_application(client, route_db_session, days_ago=6)
    received_on = _require_value(application.opened_at).date()
    pa = run_on_app_event_loop(client, lambda: route_db_session.get_one(User, practitioner.user_id))
    asked = _post_information_request(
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
    assert response.json() == {
        'data': _build_expected_application_as_its_pa_reads_it(
            application,
            status='info_requested',
            request_note='Please send your transcript.',
            requested_at=asked.json()['data']['requested_at'],
            resubmit_by=(received_on + timedelta(days=_RESUBMIT_WITHIN_DAYS)).isoformat(),
        )
    }


def test_asking_for_information_while_the_application_waits_on_the_pa_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    _ask_for_information(client, route_db_session, application, 'Please send your transcript.')

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'One more thing.'}
    )

    assert response.status_code == 409
    assert response.json() == _ALREADY_WAITING_ON_THE_PA_REFUSAL
    request_row = _fetch_latest_history_row(client, route_db_session, application)
    assert request_row.updated == {
        'status': 'info_requested',
        'request_note': 'Please send your transcript.',
    }


def test_staff_without_the_write_permission_asking_for_information_returns_403(
    client, auth_header, route_db_session
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    ks_staff_with_read_private_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    ).email

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_with_read_private_only,
        application,
        {'note': 'Please send your transcript.'},
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, application)
        == []
    )


def test_asking_for_information_on_another_states_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_submitted_application(
        client, route_db_session, days_ago=6, qualifying_license_state_code='OK'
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
    assert (
        fetch_event_types_about_records_on_app_event_loop(
            client, route_db_session, oklahoma_application
        )
        == []
    )


def test_asking_for_information_without_a_note_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {}
    )

    assert response.status_code == 422
    assert response.json() == {'code': 'VALIDATION_ERROR', 'details': ['body.note: Field required']}


def test_asking_for_information_with_a_note_of_spaces_only_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': '   '}
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.note: String should have at least 1 character'],
    }


def test_asking_for_information_with_a_note_of_4001_characters_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'x' * 4001}
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.note: String should have at most 4000 characters'],
    }


def test_asking_for_information_with_a_field_the_route_does_not_take_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.', 'resubmit_by': '2027-01-01'},
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.resubmit_by: Extra inputs are not permitted'],
    }


def test_asking_for_information_with_a_note_of_4000_characters_returns_201(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)

    response = _post_information_request(
        client, auth_header, ks_staff_who_may_review, application, {'note': 'x' * 4000}
    )

    assert response.status_code == 201, response.text


def test_reading_an_application_the_pa_resubmitted_returns_the_request_with_the_pas_reply(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    asked = _post_information_request(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {'note': 'Please send your transcript.'},
    )
    refresh_from_database(client, route_db_session, application)
    replied_at = _resubmit_with_reply(
        client, route_db_session, application, 'My transcript is attached.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        information_requests=[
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


def _store_credential_lookup_answer(
    client,
    session,
    application: ParticipationApplication,
    provider: LookupProvider,
    outcome: LookupOutcome,
    result: dict[str, Any] | None = None,
) -> str:
    """Store an answer from ``provider`` about ``application`` as the Worker does after a submission, and return when it was fetched."""

    async def _record_lookup_as_system_user() -> str:
        ctx = ChangeContext(await get_system_user_id(session), 'req-review-test')
        event = await emit_event(session, ctx, EventType.APPLICATION_SUBMITTED, application)
        lookup = await record_credential_lookup(
            session,
            ctx,
            application,
            event,
            provider,
            outcome,
            result=result,
            # The whole answer is stored beside ``result``, and no route returns it: the tests
            # that compare a whole case show that.
            raw_response={'whole': 'answer'} if result else None,
        )
        return format_time_as_json(lookup.fetched_at)

    return run_on_app_event_loop(client, _record_lookup_as_system_user)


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
def test_reading_an_application_returns_the_answer_from_nccpa_and_whether_its_last_name_differs(
    client,
    auth_header,
    route_db_session,
    ks_staff_who_may_review,
    nccpa_last_name,
    last_name_differs,
):
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    fetched_at = _store_credential_lookup_answer(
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
    fetched_at = _store_credential_lookup_answer(
        client, route_db_session, application, LookupProvider.NCCPA, outcome
    )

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


def test_reading_an_application_returns_the_newest_answer_from_nccpa(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    _store_credential_lookup_answer(
        client, route_db_session, application, LookupProvider.NCCPA, LookupOutcome.FAILED
    )
    newest_fetched_at = _store_credential_lookup_answer(
        client,
        route_db_session,
        application,
        LookupProvider.NCCPA,
        LookupOutcome.FOUND,
        _build_nccpa_result('Sample'),
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['certification'] == {
        'outcome': 'found',
        'fetched_at': newest_fetched_at,
        'status': 'Certified',
        'certified_on': '2015-09-01',
        'expires_on': '2027-12-31',
        'last_name_differs': False,
    }


_FSMB_REPORT_MADE_AT = '2026-10-01T12:00:00+00:00'
_FSMB_LICENSE_ISSUE_DATE = '2021-07-01'


def _build_fsmb_license(issuer_name: str, license_number: str, expiration_date: str) -> dict:
    """Build one license as the Worker stores it from an FSMB report."""
    return {
        'issuer_name': issuer_name,
        'license_type': 'Full',
        'status': 'Active',
        'license_number': license_number,
        'issue_date': _FSMB_LICENSE_ISSUE_DATE,
        'expiration_date': expiration_date,
        'report_date': '2026-09-15',
    }


def _store_fsmb_report(
    client, session, application: ParticipationApplication, fsmb_licenses: list[dict]
) -> str:
    """Store an FSMB report about ``application`` that holds ``fsmb_licenses`` and was made at ``_FSMB_REPORT_MADE_AT``, and return when it was fetched."""
    return _store_credential_lookup_answer(
        client,
        session,
        application,
        LookupProvider.FSMB,
        LookupOutcome.FOUND,
        {'as_of': _FSMB_REPORT_MADE_AT, 'licenses': fsmb_licenses},
    )


def _build_expected_fsmb_license(
    license_number: str | None, expires_on: str, *, number_matches: bool, expiry_matches: bool
) -> dict[str, Any]:
    """Build a license from ``_build_fsmb_license`` as the case shows it, with whether its number and date match the PA's."""
    return {
        'license_number': license_number,
        'license_type': 'Full',
        'status': 'Active',
        'issued_on': _FSMB_LICENSE_ISSUE_DATE,
        'expires_on': expires_on,
        'reported_on': '2026-09-15',
        'number_matches': number_matches,
        'expiry_matches': expiry_matches,
    }


def _build_expected_fsmb_report(fetched_at: str, licenses: list[dict]) -> dict[str, Any]:
    """Build a report from ``_store_fsmb_report`` as the case shows it, holding ``licenses``."""
    return {
        'outcome': 'found',
        'fetched_at': fetched_at,
        'as_of': '2026-10-01T12:00:00Z',
        'licenses': licenses,
    }


@pytest.mark.parametrize(
    ('fsmb_number', 'fsmb_expiration_date', 'number_matches', 'expiry_matches'),
    [
        pytest.param('PA-000123', '2027-06-30', True, True, id='the_same_number_and_date'),
        pytest.param(' pa-000123 ', '2027-06-30', True, True, id='the_number_in_small_letters'),
        pytest.param('PA-000123', '2028-06-30', True, False, id='another_date'),
        pytest.param('PA-999999', '2027-06-30', False, True, id='another_number'),
    ],
)
def test_reading_an_application_compares_the_states_license_in_the_fsmb_report_with_the_pas(
    client,
    auth_header,
    route_db_session,
    ks_staff_who_may_review,
    fsmb_number,
    fsmb_expiration_date,
    number_matches,
    expiry_matches,
):
    _, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    fetched_at = _store_fsmb_report(
        client,
        route_db_session,
        application,
        [_build_fsmb_license('KS', fsmb_number, fsmb_expiration_date)],
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license']['fsmb'] == _build_expected_fsmb_report(
        fetched_at,
        [
            _build_expected_fsmb_license(
                fsmb_number,
                fsmb_expiration_date,
                number_matches=number_matches,
                expiry_matches=expiry_matches,
            )
        ],
    )


def test_an_fsmb_license_matches_on_neither_when_the_pa_gave_no_number_or_date(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=None, claimed_license_expires_on=None
    )
    fetched_at = _store_fsmb_report(
        client,
        route_db_session,
        application,
        [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license']['fsmb'] == _build_expected_fsmb_report(
        fetched_at,
        [
            _build_expected_fsmb_license(
                'PA-000123', '2027-06-30', number_matches=False, expiry_matches=False
            )
        ],
    )


def test_an_fsmb_license_with_no_number_does_not_match_on_number_when_the_pa_gave_none(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """Two missing numbers are not the same number. The dates are both given and equal, so they match."""
    _, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number=None,
        claimed_license_expires_on=date(2027, 6, 30),
    )
    fetched_at = _store_fsmb_report(
        client,
        route_db_session,
        application,
        [{**_build_fsmb_license('KS', 'PA-000123', '2027-06-30'), 'license_number': None}],
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license']['fsmb'] == _build_expected_fsmb_report(
        fetched_at,
        [
            _build_expected_fsmb_license(
                None, '2027-06-30', number_matches=False, expiry_matches=True
            )
        ],
    )


def test_reading_an_application_shows_only_the_fsmb_licenses_its_own_state_issued(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """FSMB names the issuer by the state's code in some reports and by its name in others, and leaves it out of some."""
    _, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    fetched_at = _store_fsmb_report(
        client,
        route_db_session,
        application,
        [
            _build_fsmb_license('KS', 'BY-CODE', '2027-06-30'),
            _build_fsmb_license('OK', 'OKLAHOMA-S', '2027-06-30'),
            _build_fsmb_license('Kansas', 'BY-NAME', '2027-06-30'),
            {**_build_fsmb_license('KS', 'NO-ISSUER', '2027-06-30'), 'issuer_name': None},
        ],
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case['license']['fsmb'] == _build_expected_fsmb_report(
        fetched_at,
        [
            _build_expected_fsmb_license(
                'BY-CODE', '2027-06-30', number_matches=False, expiry_matches=True
            ),
            _build_expected_fsmb_license(
                'BY-NAME', '2027-06-30', number_matches=False, expiry_matches=True
            ),
        ],
    )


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
    fetched_at = _store_credential_lookup_answer(
        client, route_db_session, application, LookupProvider.FSMB, outcome
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        license={
            **_LICENSE_NOT_ON_RECORD,
            'fsmb': {'outcome': outcome, 'fetched_at': fetched_at, 'as_of': None, 'licenses': []},
        },
    )


def _build_decision(client, session, decision: str = 'eligible', **fields: Any) -> dict[str, Any]:
    """Build a decision a state may send, with ``fields`` replacing the values that differ.

    The background check was completed yesterday and the check of license and requirements is
    ticked. A ``not_eligible`` decision gives the reason ``nccpa_not_current``.
    """
    body: dict[str, Any] = {
        'decision': decision,
        'background_check_completed_on': (
            _get_compact_today(client, session) - timedelta(days=1)
        ).isoformat(),
        'checked_license_and_requirements': True,
    }
    if decision == 'not_eligible':
        body['denial_reason_code'] = 'nccpa_not_current'
    return {**body, **fields}


def _post_decision(
    client, auth_header, email: str, application: ParticipationApplication, body: dict[str, Any]
):
    """POST ``body`` as the state's decision on ``application``, as ``email``, and return the response."""
    return client.post(
        f'{_KANSAS_APPLICATIONS_ENDPOINT}/{application.public_id}/decision',
        json=body,
        headers=auth_header(email),
    )


def _make_application_with_kansas_license_on_record(
    client, session
) -> tuple[Practitioner, ParticipationApplication]:
    """Insert a PA's application giving license PA-000123, expiring 2027-06-30, and Kansas's record of that license, linked to nobody yet."""
    practitioner, application = _make_application_with_full_profile(
        client,
        session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    make_kansas_license_on_record(
        client,
        session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    return practitioner, application


def _fetch_kansas_license(client, session) -> QualifyingLicense | None:
    """Return Kansas's record of license PA-000123 as the database now has it, or None."""

    async def _select_kansas_license() -> QualifyingLicense | None:
        statement = select(QualifyingLicense).where(
            col(QualifyingLicense.state_code) == 'KS',
            col(QualifyingLicense.license_number) == 'PA-000123',
        )
        license = (await session.scalars(statement)).one_or_none()
        if license is not None:
            await session.refresh(license)
        return license

    return run_on_app_event_loop(client, _select_kansas_license)


def _fetch_user_id(client, session, email: str) -> int:
    """Return the ID of the user whose email is ``email``."""

    async def _select_user_id_by_email() -> int:
        return (await session.scalars(select(User.id).where(col(User.email) == email))).one()

    return run_on_app_event_loop(client, _select_user_id_by_email)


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
    refresh_from_database(client, route_db_session, application)
    assert response.json() == {
        'data': _build_expected_row(
            practitioner,
            application,
            status='eligible',
            age_days=_RECEIVED_DAYS_AGO,
            decided_at=format_time_as_json(_require_value(application.decided_at)),
        )
    }


def test_finding_a_pa_eligible_stores_the_decision_on_the_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)
    decision = _build_decision(client, route_db_session)

    response = _post_decision(client, auth_header, ks_staff_who_may_review, application, decision)

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, application)
    license = _require_value(_fetch_kansas_license(client, route_db_session))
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
        'license_verified_at': application.decided_at,
        'license_verified_by': staff_id,
        'denial_reason_code': None,
    }


def test_finding_a_pa_eligible_links_the_states_license_to_the_pa_and_marks_it_verified(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_kansas_license_on_record(
        client, route_db_session
    )
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, application)
    license = _require_value(_fetch_kansas_license(client, route_db_session))
    assert license.model_dump(
        include={'practitioner_id', 'verified_by', 'verified_at', 'source'}
    ) == {
        'practitioner_id': practitioner.id,
        'verified_by': staff_id,
        'verified_at': application.decided_at,
        'source': 'manual',
    }


def test_finding_a_pa_eligible_marks_each_group_of_their_profile_fields_verified_by_the_state(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """A PA's profile fields are verified in five groups: identity, residence, contact, education and certification."""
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
    decided_at = refresh_from_database(client, route_db_session, application).decided_at
    refresh_from_database(client, route_db_session, practitioner)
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
        'identity_verified_at': decided_at,
        'residence_verified_by_state': 'KS',
        'residence_verified_at': decided_at,
        'contact_verified_by_state': 'KS',
        'contact_verified_at': decided_at,
        'education_verified_by_state': 'KS',
        'education_verified_at': decided_at,
        'certification_verified_by_state': 'KS',
        'certification_verified_at': decided_at,
    }


def test_finding_a_pa_eligible_sets_their_state_of_qualifying_license_to_the_deciding_state(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_kansas_license_on_record(
        client, route_db_session
    )
    assert practitioner.current_qualifying_license_state_code is None

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session),
    )

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, practitioner)
    assert practitioner.current_qualifying_license_state_code == 'KS'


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
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, application
    ) == [EventType.APPLICATION_ELIGIBLE]


def test_finding_a_pa_eligible_from_a_license_fsmb_reported_records_it_as_the_states(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    _store_fsmb_report(
        client,
        route_db_session,
        application,
        [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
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
    license = _require_value(_fetch_kansas_license(client, route_db_session))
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
        'status_effective_on': _get_compact_today(client, route_db_session),
        'is_unrestricted': True,
        'issued_on': date.fromisoformat(_FSMB_LICENSE_ISSUE_DATE),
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
def test_finding_a_pa_eligible_with_no_license_on_record_returns_409_and_leaves_the_application_submitted(
    client, auth_header, route_db_session, ks_staff_who_may_review, fsmb_licenses
):
    _, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    if fsmb_licenses is not None:
        _store_fsmb_report(client, route_db_session, application, fsmb_licenses)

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
    assert refresh_from_database(client, route_db_session, application).status == 'submitted'


def test_finding_a_pa_who_gave_no_license_number_eligible_returns_409(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number=None
    )
    _store_fsmb_report(
        client,
        route_db_session,
        application,
        [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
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


def test_finding_a_pa_eligible_with_a_license_linked_to_another_pa_returns_409_and_leaves_the_application_submitted(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(
        client, route_db_session, claimed_license_number='PA-000123'
    )

    async def _insert_another_pas_license() -> None:
        another_pa = await make_practitioner(route_db_session)
        await make_qualifying_license(
            route_db_session, another_pa, state_code='KS', license_number='PA-000123'
        )

    run_on_app_event_loop(client, _insert_another_pas_license)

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
    assert refresh_from_database(client, route_db_session, application).status == 'submitted'


def test_finding_a_pa_not_eligible_stores_the_reason_on_the_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    staff_id = _fetch_user_id(client, route_db_session, ks_staff_who_may_review)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(
            client, route_db_session, 'not_eligible', denial_reason_code='nccpa_not_current'
        ),
    )

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, application)
    assert application.model_dump(
        include={'status', 'denial_reason_code', 'decided_by', 'qualifying_license_id'}
    ) == {
        'status': 'denied',
        'denial_reason_code': 'nccpa_not_current',
        'decided_by': staff_id,
        'qualifying_license_id': None,
    }


def test_finding_a_pa_not_eligible_changes_nothing_on_the_pas_profile(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    """Only an eligible decision marks the profile verified and sets the PA's state of qualifying license."""
    practitioner, application = _make_application_with_full_profile(client, route_db_session)
    profile_before_the_decision = practitioner.model_dump()

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, practitioner)
    assert practitioner.model_dump() == profile_before_the_decision


def test_finding_a_pa_not_eligible_emits_the_application_denied_event(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 200, response.text
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, application
    ) == [EventType.APPLICATION_DENIED]


def test_a_decision_without_the_check_of_license_and_requirements_ticked_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, checked_license_and_requirements=False),
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.checked_license_and_requirements: Input should be True'],
    }


def test_a_not_eligible_decision_without_a_reason_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        {**_build_decision(client, route_db_session, 'eligible'), 'decision': 'not_eligible'},
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': [
            'body: Value error, denial_reason_code is given with not_eligible, and only then'
        ],
    }


def test_an_eligible_decision_with_a_reason_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(
            client, route_db_session, 'eligible', denial_reason_code='nccpa_not_current'
        ),
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': [
            'body: Value error, denial_reason_code is given with not_eligible, and only then'
        ],
    }


@pytest.mark.parametrize(
    'denial_reason_code',
    [
        pytest.param('eligibility_other', id='the_reason_other'),
        pytest.param('fee_not_paid', id='a_reason_for_refusing_something_else'),
    ],
)
def test_a_not_eligible_decision_with_a_reason_staff_cannot_choose_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review, denial_reason_code
):
    """Staff choose from ``_DENIAL_REASONS_TO_CHOOSE_FROM``, the list the case returns."""
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(
            client, route_db_session, 'not_eligible', denial_reason_code=denial_reason_code
        ),
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.denial_reason_code: Not a reason to choose from'],
    }


def test_a_decision_with_a_field_the_route_does_not_take_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, background_check_results='clear'),
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['body.background_check_results: Extra inputs are not permitted'],
    }


def test_a_decision_with_a_background_check_completed_today_returns_200(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    today = _get_compact_today(client, route_db_session)

    response = _post_decision(
        client,
        auth_header,
        ks_staff_who_may_review,
        application,
        _build_decision(client, route_db_session, background_check_completed_on=today.isoformat()),
    )

    assert response.status_code == 200, response.text


def test_a_decision_with_a_background_check_completed_tomorrow_returns_422(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_kansas_license_on_record(client, route_db_session)
    tomorrow = _get_compact_today(client, route_db_session) + timedelta(days=1)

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
    ks_staff_with_read_private_only = make_state_staff_with_grants(
        client, route_db_session, 'KS', ['read_private']
    ).email

    response = _post_decision(
        client,
        auth_header,
        ks_staff_with_read_private_only,
        application,
        _build_decision(client, route_db_session, 'not_eligible'),
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}


def test_recording_a_decision_on_another_states_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, oklahoma_application = _make_application_with_full_profile(
        client, route_db_session, qualifying_license_state_code='OK'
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


def _post_decision_with_document(
    client,
    auth_header,
    session,
    email: str,
    application: ParticipationApplication,
    document: Document,
):
    """POST a not-eligible decision on ``application`` that attaches ``document``, as ``email``, and return the response."""
    body = _build_decision(client, session, 'not_eligible', document_ids=[str(document.public_id)])
    return _post_decision(client, auth_header, email, application, body)


def test_a_decision_attaches_the_states_document_to_the_application(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    document = insert_unattached_state_document(client, route_db_session, ks_staff_who_may_review)

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 200, response.text
    refresh_from_database(client, route_db_session, document)
    assert document.model_dump(include={'owner_type', 'owner_id'}) == {
        'owner_type': 'participation_application',
        'owner_id': application.id,
    }


def _decide_with_a_document_attached(
    client, auth_header, session, ks_staff_email: str
) -> tuple[Practitioner, ParticipationApplication, Document]:
    """Insert a PA's application to Kansas, and record on it, as ``ks_staff_email``, a not-eligible decision with a document that user uploaded.

    Return the PA, the application and the document.
    """
    practitioner, application = _make_application_with_full_profile(client, session)
    document = insert_unattached_state_document(client, session, ks_staff_email, 'KS')
    response = _post_decision_with_document(
        client, auth_header, session, ks_staff_email, application, document
    )
    assert response.status_code == 200, response.text
    refresh_from_database(client, session, application)
    return practitioner, application, document


def test_a_document_attached_to_a_decision_is_returned_to_staff_of_the_deciding_state(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, _, document = _decide_with_a_document_attached(
        client, auth_header, route_db_session, ks_staff_who_may_review
    )

    response = client.get(
        f'/api/states/KS/documents/{document.public_id}',
        headers=auth_header(ks_staff_who_may_review),
    )

    assert response.status_code == 200, response.text
    assert response.json() == {'data': build_expected_state_document(document)}


def test_staff_of_another_state_reading_a_document_attached_to_a_decision_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, _, document = _decide_with_a_document_attached(
        client, auth_header, route_db_session, ks_staff_who_may_review
    )
    ok_state_staff = make_state_staff_with_grants(
        client, route_db_session, 'OK', ['read_private']
    ).email

    response = client.get(
        f'/api/states/OK/documents/{document.public_id}', headers=auth_header(ok_state_staff)
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_the_pa_reading_a_document_attached_to_the_decision_on_their_application_returns_404(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, _, document = _decide_with_a_document_attached(
        client, auth_header, route_db_session, ks_staff_who_may_review
    )
    pa = run_on_app_event_loop(client, lambda: route_db_session.get_one(User, practitioner.user_id))

    response = client.get(
        f'/api/me/documents/{document.public_id}', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_a_document_attached_to_a_decision_is_not_listed_on_the_pas_application(
    client, auth_header, pa_auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application, _ = _decide_with_a_document_attached(
        client, auth_header, route_db_session, ks_staff_who_may_review
    )
    pa = run_on_app_event_loop(client, lambda: route_db_session.get_one(User, practitioner.user_id))

    response = client.get(
        f'/api/me/applications/{application.public_id}', headers=pa_auth_header(pa.email)
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        'data': _build_expected_application_as_its_pa_reads_it(
            application, status='denied', documents=[]
        )
    }


def test_a_decision_with_a_document_another_user_uploaded_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    another_ks_staff = make_state_staff_with_grants(client, route_db_session, 'KS', ['write']).email
    document_another_user_uploaded = insert_unattached_state_document(
        client, route_db_session, another_ks_staff, 'KS'
    )

    response = _post_decision_with_document(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        application,
        document_another_user_uploaded,
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_a_decision_with_a_document_the_caller_uploaded_for_another_state_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_application_with_full_profile(client, route_db_session)
    document_uploaded_for_oklahoma = insert_unattached_state_document(
        client, route_db_session, ks_staff_who_may_review, 'OK'
    )

    response = _post_decision_with_document(
        client,
        auth_header,
        route_db_session,
        ks_staff_who_may_review,
        application,
        document_uploaded_for_oklahoma,
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such document']}


def test_a_decision_with_a_document_already_attached_to_an_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, decided_application = _make_application_with_full_profile(client, route_db_session)
    document = insert_unattached_state_document(client, route_db_session, ks_staff_who_may_review)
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
    document = insert_unattached_state_document(
        client, route_db_session, ks_staff_who_may_review, scan_status='pending'
    )

    response = _post_decision_with_document(
        client, auth_header, route_db_session, ks_staff_who_may_review, application, document
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'DOCUMENT_NOT_CLEAN', 'details': ['license-check.pdf']}


def test_reading_an_application_with_the_license_in_the_states_records_returns_may_find_eligible_true(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        license=_LICENSE_NOT_ON_RECORD
        | {'on_record': on_record, 'number_matches': True, 'expiry_matches': True},
        may_find_eligible=True,
    )


def test_reading_an_application_with_the_license_in_the_fsmb_report_alone_returns_may_find_eligible_true(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    fetched_at = _store_fsmb_report(
        client,
        route_db_session,
        application,
        [_build_fsmb_license('KS', 'PA-000123', '2027-06-30')],
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    fsmb_report = _build_expected_fsmb_report(
        fetched_at,
        [
            _build_expected_fsmb_license(
                'PA-000123', '2027-06-30', number_matches=True, expiry_matches=True
            )
        ],
    )
    assert case == _build_expected_case(
        practitioner,
        application,
        license=_LICENSE_NOT_ON_RECORD | {'fsmb': fsmb_report},
        may_find_eligible=True,
    )


def test_reading_an_application_waiting_on_the_pa_returns_may_find_eligible_false_though_its_license_is_on_record(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    practitioner, application = _make_application_with_full_profile(
        client,
        route_db_session,
        claimed_license_number='PA-000123',
        claimed_license_expires_on=date(2027, 6, 30),
    )
    on_record = make_kansas_license_on_record(
        client,
        route_db_session,
        practitioner,
        'PA-000123',
        expires_on=date(2027, 6, 30),
        practitioner_id=None,
    )
    requested_at = _ask_for_information(
        client, route_db_session, application, 'Please send your transcript.'
    )

    case = _read_application_case(client, auth_header, ks_staff_who_may_review, application)

    assert case == _build_expected_case(
        practitioner,
        application,
        license=_LICENSE_NOT_ON_RECORD
        | {'on_record': on_record, 'number_matches': True, 'expiry_matches': True},
        may_find_eligible=False,
        **_build_expected_case_fields_while_waiting_on_the_pa(
            application, requested_at, 'Please send your transcript.'
        ),
    )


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
    refresh_from_database(client, route_db_session, application)
    assert response.json() == {
        'data': _build_expected_row(
            practitioner,
            application,
            status='withdrawn',
            age_days=61,
            withdrawn_at=format_time_as_json(application.withdrawn_at),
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

    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, application
    ) == [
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
    refresh_from_database(client, route_db_session, application)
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
    refresh_from_database(client, route_db_session, application)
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
    reader = make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private']).email

    response = _post_withdrawal(client, auth_header, reader, application)

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You need the write permission']}
    assert refresh_from_database(client, route_db_session, application).status == 'info_requested'


def test_withdrawing_another_state_s_application_returns_404(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_unanswered_application(
        client, route_db_session, days_ago=61, qualifying_license_state_code='OK'
    )

    response = _post_withdrawal(client, auth_header, ks_staff_who_may_review, application)

    assert response.status_code == 404
    assert response.json() == _NO_SUCH_APPLICATION
    assert refresh_from_database(client, route_db_session, application).status == 'info_requested'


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
    reader = make_state_staff_with_grants(client, route_db_session, 'KS', grants).email

    case = _read_application_case(client, auth_header, reader, application)

    assert case['may_withdraw'] is may_withdraw


def test_a_request_names_the_colleague_who_asked_and_says_when_the_reader_asked(
    client, auth_header, route_db_session, ks_staff_who_may_review
):
    _, application = _make_submitted_application(client, route_db_session, days_ago=6)
    colleague = make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private']).email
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
