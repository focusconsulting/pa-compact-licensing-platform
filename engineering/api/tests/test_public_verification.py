"""GET /api/public/privilege-holders: anyone confirms a PA's compact privileges, and learns nothing else."""

import logging
import uuid
from datetime import date, datetime, timezone
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api import days
from licensing_api.repo.adverse_action import AdverseActionTarget
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.routes.public_verification import (
    PrivilegeHolder,
    PrivilegeHolderSummary,
    PublicPrivilege,
    StateRef,
)
from scripts.export_openapi import build_openapi_document
from tests.factories import (
    make_adverse_action,
    make_eligible_application,
    make_practitioner,
    make_privilege,
    make_submitted_request,
)
from tests.route_helpers import run_on_app_event_loop

_PRIVILEGE_HOLDERS_ENDPOINT = '/api/public/privilege-holders'
_KANSAS = {'code': 'KS', 'name': 'Kansas'}
_MISSOURI = {'code': 'MO', 'name': 'Missouri'}
_OKLAHOMA = {'code': 'OK', 'name': 'Oklahoma'}
# Every PA these tests make has this first name, and a last name of their own.
_FIRST_NAME = 'Avery'
# Every privilege these tests make is issued at this time, which is 2 June in New York, the
# reference time zone, as well as in UTC, and expires on this date, unless the test gives another.
_ISSUED_AT = datetime(2026, 6, 2, 15, tzinfo=timezone.utc)
_ISSUED_ON = '2026-06-02'
_EXPIRES_ON = date(2027, 12, 31)
# A privilege a state has deactivated, with a reason and a note the public must not see.
_DEACTIVATED_PRIVILEGE_FIELDS: dict[str, Any] = {
    'administrator_status': AdministratorStatus.INACTIVE,
    'deactivation_reason': DeactivationReason.QUALIFYING_LICENSE_ADVERSE_ACTION,
    'deactivated_at': datetime(2026, 8, 1, tzinfo=timezone.utc),
    'deactivation_note': 'Markernote from the state',
}


def _unique_last_name() -> str:
    """Return a last name no other test or seed row has, so a search finds only this test's rows."""
    return f'Verify{uuid.uuid4().hex[:10]}'


def _unique_privilege_number(state_code: str) -> str:
    return f'PA-{state_code}-{uuid.uuid4().int % 10**9:09d}'


async def _make_privilege_in_state(
    session: AsyncSession,
    application: ParticipationApplication,
    state_code: str,
    **privilege_fields: Any,
) -> Privilege:
    """Insert a privilege in ``state_code`` for the PA who made ``application``, issued at ``_ISSUED_AT`` and expiring on ``_EXPIRES_ON`` unless ``privilege_fields`` say otherwise."""
    fields = {'issued_at': _ISSUED_AT, 'expires_on': _EXPIRES_ON, **privilege_fields}
    request = await make_submitted_request(
        session,
        application,
        remote_state_code=state_code,
        ql_expires_on_snapshot=fields['expires_on'],
    )
    return await make_privilege(
        session, request, privilege_number=_unique_privilege_number(state_code), **fields
    )


async def _make_kansas_pa_with_oklahoma_privilege(
    session: AsyncSession, *, last_name: str | None = None, **privilege_fields: Any
) -> tuple[Practitioner, ParticipationApplication, Privilege]:
    """Insert a PA whose state of qualifying license is Kansas and who holds one Oklahoma privilege.

    Return the PA, their application, and the privilege. ``last_name`` is unique when not given.
    """
    practitioner = await make_practitioner(
        session,
        legal_first_name=_FIRST_NAME,
        legal_last_name=last_name or _unique_last_name(),
        current_qualifying_license_state_code='KS',
    )
    application = await make_eligible_application(session, practitioner)
    privilege = await _make_privilege_in_state(session, application, 'OK', **privilege_fields)
    return practitioner, application, privilege


def _search_privilege_holders(client: TestClient, **params: Any) -> list[dict[str, Any]]:
    """Return the holders a search finds, after checking the search returned 200."""
    response = client.get(_PRIVILEGE_HOLDERS_ENDPOINT, params=params)
    assert response.status_code == 200, response.text
    return response.json()['data']


def _get_privilege_holder(client: TestClient, practitioner: Practitioner) -> dict[str, Any]:
    """Return the public record of one holder, after checking the request returned 200."""
    response = client.get(f'{_PRIVILEGE_HOLDERS_ENDPOINT}/{practitioner.public_id}')
    assert response.status_code == 200, response.text
    return response.json()['data']


def _get_only_privilege(client: TestClient, practitioner: Practitioner) -> dict[str, Any]:
    """Return the one privilege on a holder's public record, failing if there is any other number."""
    (privilege,) = _get_privilege_holder(client, practitioner)['privileges']
    return privilege


def _search_result_for_kansas_pa_with_oklahoma_privilege(
    practitioner: Practitioner,
) -> dict[str, Any]:
    return {
        'id': str(practitioner.public_id),
        'first_name': _FIRST_NAME,
        'last_name': practitioner.legal_last_name,
        'name_suffix': None,
        'state_of_qualifying_license': _KANSAS,
        'privilege_states': [_OKLAHOMA],
    }


def test_a_name_search_without_signing_in_returns_the_holder(client, route_db_session):
    practitioner, _, _ = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )

    response = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT,
        params={'first_name': _FIRST_NAME, 'last_name': practitioner.legal_last_name},
    )

    assert response.status_code == 200
    assert response.json() == {
        'data': [
            {
                'id': str(practitioner.public_id),
                'first_name': _FIRST_NAME,
                'last_name': practitioner.legal_last_name,
                'name_suffix': None,
                'state_of_qualifying_license': _KANSAS,
                'privilege_states': [_OKLAHOMA],
            }
        ],
        'page': {'number': 1, 'size': 25, 'total': 1},
    }


def test_getting_a_holder_returns_each_privilege_with_its_status_and_dates(
    client, route_db_session
):
    practitioner, _, privilege = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )

    assert _get_privilege_holder(client, practitioner) == {
        'id': str(practitioner.public_id),
        'first_name': _FIRST_NAME,
        'last_name': practitioner.legal_last_name,
        'name_suffix': None,
        'state_of_qualifying_license': _KANSAS,
        'privileges': [
            {
                'state': _OKLAHOMA,
                'number': privilege.privilege_number,
                'status': 'active',
                'issued_on': _ISSUED_ON,
                'expires_on': _EXPIRES_ON.isoformat(),
            }
        ],
    }


@pytest.mark.parametrize(
    ('model', 'fields'),
    [
        (StateRef, {'code', 'name'}),
        (PublicPrivilege, {'state', 'number', 'status', 'issued_on', 'expires_on'}),
        (
            PrivilegeHolderSummary,
            {
                'id',
                'first_name',
                'last_name',
                'name_suffix',
                'state_of_qualifying_license',
                'privilege_states',
            },
        ),
        (
            PrivilegeHolder,
            {
                'id',
                'first_name',
                'last_name',
                'name_suffix',
                'state_of_qualifying_license',
                'privileges',
            },
        ),
    ],
    ids=lambda value: getattr(value, '__name__', ''),
)
def test_each_public_response_model_has_exactly_the_approved_fields_and_forbids_others(
    model, fields
):
    """Adding a field here makes it public: check it against Rule 4 §4.5(b)-(d) first."""
    assert set(model.model_fields) == fields
    assert model.model_config['extra'] == 'forbid'


def _collect_referenced_schema_names(
    schema: Any, schemas: dict[str, Any], found: set[str]
) -> set[str]:
    """Add to ``found``, and return, the name of every component schema that ``schema`` refers to, directly or through another schema.

    ``schema`` is any part of an OpenAPI document, and ``schemas`` the document's component schemas by name.
    """
    if isinstance(schema, dict):
        if '$ref' in schema:
            name = schema['$ref'].rsplit('/', 1)[1]
            if name not in found:
                found.add(name)
                _collect_referenced_schema_names(schemas[name], schemas, found)
        for value in schema.values():
            _collect_referenced_schema_names(value, schemas, found)
    elif isinstance(schema, list):
        for value in schema:
            _collect_referenced_schema_names(value, schemas, found)
    return found


def test_the_openapi_document_shows_only_the_approved_models_in_public_responses():
    """A model added to a public response, even nested inside another, fails here until it is approved."""
    openapi = build_openapi_document()
    schemas = openapi['components']['schemas']
    success_bodies = [
        response['content']['application/json']['schema']
        for path, operations in openapi['paths'].items()
        if path.startswith(_PRIVILEGE_HOLDERS_ENDPOINT)
        for operation in operations.values()
        for status, response in operation['responses'].items()
        if status.startswith('2')
    ]

    names = _collect_referenced_schema_names(success_bodies, schemas, set())

    approved_models = {'StateRef', 'PublicPrivilege', 'PrivilegeHolderSummary', 'PrivilegeHolder'}
    # Data_ and Paged_ schemas only wrap a model. Page holds page numbers, and
    # PublicPrivilegeStatus the three statuses checked below.
    names_without_wrappers = {name for name in names if not name.startswith(('Data_', 'Paged_'))}
    assert names_without_wrappers == approved_models | {'Page', 'PublicPrivilegeStatus'}
    assert [name for name in approved_models if schemas[name]['additionalProperties']] == []
    assert schemas['PublicPrivilegeStatus']['enum'] == ['active', 'expired', 'inactive']


async def _make_holder_with_private_data(
    session: AsyncSession,
) -> tuple[Practitioner, Privilege, list[str]]:
    """Insert a holder with every private field set to a value a response must never contain.

    The holder's privilege is deactivated, with a reason and a note, and their license has an
    adverse action. Return the holder, the privilege, and the values that must not appear.
    """
    practitioner = await make_practitioner(
        session,
        legal_first_name=_FIRST_NAME,
        legal_middle_name='Markermiddle',
        legal_last_name=_unique_last_name(),
        current_qualifying_license_state_code='KS',
        date_of_birth=date(1961, 2, 3),
        npi='1961020399',
        phone='555-0142-777',
        correspondence_email='marker-private@example.com',
        residence_line1='77 Marker Street',
        residence_city='Markerville',
        pa_program_name='Marker University',
        nccpa_certification_number='MARKER-NCCPA',
    )
    application = await make_eligible_application(session, practitioner)
    privilege = await _make_privilege_in_state(
        session, application, 'OK', **_DEACTIVATED_PRIVILEGE_FIELDS
    )
    license = await session.get(QualifyingLicense, application.qualifying_license_id)
    assert license is not None
    await make_adverse_action(
        session,
        privilege,
        against=AdverseActionTarget.QUALIFYING_LICENSE,
        privilege_id=None,
        qualifying_license_id=license.id,
        reporting_state_code='KS',
        summary='Markersummary of the order',
    )
    return (
        practitioner,
        privilege,
        [
            'Markermiddle',
            '1961-02-03',
            '1961020399',
            '555-0142-777',
            'marker-private@example.com',
            '77 Marker Street',
            'Markerville',
            'Marker University',
            'MARKER-NCCPA',
            'Markernote',
            'Markersummary',
            license.license_number,
            'suspension',
            'reason',
            'adverse',
            *DeactivationReason,
        ],
    )


def test_no_private_field_reaches_a_public_response(client, route_db_session):
    practitioner, _, private_values = run_on_app_event_loop(
        client, partial(_make_holder_with_private_data, route_db_session)
    )

    search = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT,
        params={'first_name': _FIRST_NAME, 'last_name': practitioner.legal_last_name},
    )
    holder = client.get(f'{_PRIVILEGE_HOLDERS_ENDPOINT}/{practitioner.public_id}')

    assert search.status_code == holder.status_code == 200
    assert [value for value in private_values if value in search.text + holder.text] == []


def test_a_deactivated_privilege_is_shown_as_inactive_with_no_reason_and_no_expiry_date(
    client, route_db_session
):
    practitioner, privilege, _ = run_on_app_event_loop(
        client, partial(_make_holder_with_private_data, route_db_session)
    )

    assert _get_only_privilege(client, practitioner) == {
        'state': _OKLAHOMA,
        'number': privilege.privilege_number,
        'status': 'inactive',
        'issued_on': _ISSUED_ON,
        'expires_on': None,
    }


async def _make_holder_whose_privilege_expires_in(
    session: AsyncSession, days_from_today: int
) -> tuple[Practitioner, Privilege]:
    """Insert a holder whose privilege expires ``days_from_today`` days after today's date in the reference time zone. Return the holder and the privilege."""
    today = await days.get_compact_today(session)
    expires_on = days.add_days(today, days_from_today)
    practitioner, _, privilege = await _make_kansas_pa_with_oklahoma_privilege(
        session, expires_on=expires_on
    )
    return practitioner, privilege


@pytest.mark.parametrize(
    ('days_from_today', 'status', 'shows_expiry_date'),
    [(0, 'active', True), (-1, 'expired', False)],
    ids=['expires_today', 'expired_yesterday'],
)
def test_a_privilege_is_active_with_its_expiry_date_through_that_date_and_expired_with_none_after(
    client, route_db_session, days_from_today, status, shows_expiry_date
):
    practitioner, privilege = run_on_app_event_loop(
        client,
        partial(_make_holder_whose_privilege_expires_in, route_db_session, days_from_today),
    )

    assert _get_only_privilege(client, practitioner) == {
        'state': _OKLAHOMA,
        'number': privilege.privilege_number,
        'status': status,
        'issued_on': _ISSUED_ON,
        'expires_on': privilege.expires_on.isoformat() if shows_expiry_date else None,
    }


async def _make_holder_with_adverse_action(
    session: AsyncSession, *, is_public: bool
) -> tuple[Practitioner, Privilege]:
    practitioner, _, privilege = await _make_kansas_pa_with_oklahoma_privilege(session)
    await make_adverse_action(session, privilege, is_public=is_public)
    return practitioner, privilege


@pytest.mark.parametrize('is_public', [True, False], ids=['public_action', 'non_public_action'])
def test_a_privilege_with_an_adverse_action_is_shown_as_inactive_whether_or_not_the_action_is_public(
    client, route_db_session, is_public
):
    """The public record is the same in both cases, so it does not show that a non-public action exists."""
    practitioner, privilege = run_on_app_event_loop(
        client, partial(_make_holder_with_adverse_action, route_db_session, is_public=is_public)
    )

    assert _get_only_privilege(client, practitioner) == {
        'state': _OKLAHOMA,
        'number': privilege.privilege_number,
        'status': 'inactive',
        'issued_on': _ISSUED_ON,
        'expires_on': None,
    }


async def _make_holder_with_privilege_issued_at(
    session: AsyncSession, issued_at: datetime
) -> tuple[Practitioner, Privilege]:
    practitioner, _, privilege = await _make_kansas_pa_with_oklahoma_privilege(
        session, issued_at=issued_at
    )
    return practitioner, privilege


@pytest.mark.parametrize(
    ('issued_at', 'issued_on'),
    [
        # 23:30 and 00:30 in New York, the reference time zone (ADR-0006); both are 3 June in UTC.
        (datetime(2026, 6, 3, 3, 30, tzinfo=timezone.utc), '2026-06-02'),
        (datetime(2026, 6, 3, 4, 30, tzinfo=timezone.utc), '2026-06-03'),
    ],
    ids=['half_an_hour_before_midnight_in_new_york', 'half_an_hour_after_midnight_in_new_york'],
)
def test_the_issue_date_is_the_day_in_the_reference_time_zone(
    client, route_db_session, issued_at, issued_on
):
    practitioner, privilege = run_on_app_event_loop(
        client, partial(_make_holder_with_privilege_issued_at, route_db_session, issued_at)
    )

    assert _get_only_privilege(client, practitioner) == {
        'state': _OKLAHOMA,
        'number': privilege.privilege_number,
        'status': 'active',
        'issued_on': issued_on,
        'expires_on': _EXPIRES_ON.isoformat(),
    }


def test_a_name_search_ignores_case_and_surrounding_spaces(client, route_db_session):
    practitioner, _, _ = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )
    last_name = practitioner.legal_last_name
    assert last_name is not None

    found = _search_privilege_holders(
        client, first_name=' aVeRy ', last_name=f' {last_name.upper()} '
    )

    assert found == [_search_result_for_kansas_pa_with_oklahoma_privilege(practitioner)]


def test_a_name_search_finds_a_whole_name_and_nothing_for_part_of_one(client, route_db_session):
    practitioner, _, _ = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )
    last_name = practitioner.legal_last_name
    assert last_name is not None

    whole_name = _search_privilege_holders(client, first_name='Avery', last_name=last_name)
    part_of_first_name = _search_privilege_holders(client, first_name='Aver', last_name=last_name)
    part_of_last_name = _search_privilege_holders(
        client, first_name='Avery', last_name=last_name[:-1]
    )

    assert whole_name == [_search_result_for_kansas_pa_with_oklahoma_privilege(practitioner)]
    assert part_of_first_name == []
    assert part_of_last_name == []


async def _make_kansas_pa_with_no_privilege(session: AsyncSession) -> Practitioner:
    """Insert a PA with an eligible application who has never been issued a privilege."""
    practitioner = await make_practitioner(
        session,
        legal_first_name=_FIRST_NAME,
        legal_last_name=_unique_last_name(),
        current_qualifying_license_state_code='KS',
    )
    await make_eligible_application(session, practitioner)
    return practitioner


def test_a_name_search_does_not_return_a_pa_who_holds_no_privilege(client, route_db_session):
    practitioner = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_no_privilege, route_db_session)
    )

    found = _search_privilege_holders(
        client, first_name=_FIRST_NAME, last_name=practitioner.legal_last_name
    )

    assert found == []


def test_getting_a_pa_who_holds_no_privilege_returns_the_same_404_as_an_unknown_id(
    client, route_db_session
):
    practitioner = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_no_privilege, route_db_session)
    )

    unknown_id = client.get(f'{_PRIVILEGE_HOLDERS_ENDPOINT}/{uuid.uuid4()}')
    pa_with_no_privilege = client.get(f'{_PRIVILEGE_HOLDERS_ENDPOINT}/{practitioner.public_id}')

    assert unknown_id.status_code == pa_with_no_privilege.status_code == 404
    assert (
        unknown_id.json()
        == pa_with_no_privilege.json()
        == {
            'code': 'NOT_FOUND',
            'details': ['No such privilege holder'],
        }
    )


async def _make_privilege_for_pa_with_no_state_of_qualifying_license(
    session: AsyncSession,
) -> Privilege:
    practitioner = await make_practitioner(
        session, legal_last_name=_unique_last_name(), current_qualifying_license_state_code=None
    )
    application = await make_eligible_application(session, practitioner)
    return await _make_privilege_in_state(session, application, 'OK')


def test_a_privilege_number_search_does_not_return_a_holder_with_no_state_of_qualifying_license(
    client, route_db_session
):
    # Every public record names the holder's state of qualifying license, so a holder whose
    # record has none recorded is left out of the search and does not break the response.
    privilege = run_on_app_event_loop(
        client,
        partial(_make_privilege_for_pa_with_no_state_of_qualifying_license, route_db_session),
    )

    assert _search_privilege_holders(client, privilege_number=privilege.privilege_number) == []


async def _make_two_holders_with_the_same_name(session: AsyncSession) -> tuple[str, set[str]]:
    """Insert two holders who share a first and last name. Return the last name and the two holders' public IDs."""
    last_name = _unique_last_name()
    first_holder, _, _ = await _make_kansas_pa_with_oklahoma_privilege(session, last_name=last_name)
    second_holder, _, _ = await _make_kansas_pa_with_oklahoma_privilege(
        session, last_name=last_name
    )
    return last_name, {str(first_holder.public_id), str(second_holder.public_id)}


def test_holders_with_the_same_name_come_in_the_same_order_page_by_page_as_on_one_page(
    client, route_db_session
):
    """Two holders who sort equally must keep one order, or a holder could appear on two pages and another on none."""
    last_name, holder_ids = run_on_app_event_loop(
        client, partial(_make_two_holders_with_the_same_name, route_db_session)
    )
    name = {'first_name': _FIRST_NAME, 'last_name': last_name}

    ids_on_one_page = [holder['id'] for holder in _search_privilege_holders(client, **name)]
    ids_on_two_pages_of_one = [
        _search_privilege_holders(client, **name, page=page, page_size=1)[0]['id']
        for page in (1, 2)
    ]

    assert set(ids_on_one_page) == holder_ids
    assert ids_on_two_pages_of_one == ids_on_one_page


def test_a_privilege_number_search_is_case_insensitive(client, route_db_session):
    practitioner, _, privilege = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )
    expected = [_search_result_for_kansas_pa_with_oklahoma_privilege(practitioner)]

    as_issued = _search_privilege_holders(client, privilege_number=privilege.privilege_number)
    in_lower_case = _search_privilege_holders(
        client, privilege_number=privilege.privilege_number.lower()
    )

    assert as_issued == expected
    assert in_lower_case == expected


def test_a_privilege_number_search_for_a_number_never_issued_returns_no_holders(client):
    assert _search_privilege_holders(client, privilege_number='PA-OK-000000000') == []


async def _make_holder_with_two_oklahoma_privileges_and_one_missouri(
    session: AsyncSession,
) -> Practitioner:
    """Insert a holder with an expired Oklahoma privilege, a later Oklahoma privilege, as after a new application, and a Missouri privilege."""
    practitioner, application, _ = await _make_kansas_pa_with_oklahoma_privilege(
        session, expires_on=date(2026, 1, 31)
    )
    await _make_privilege_in_state(session, application, 'OK')
    await _make_privilege_in_state(session, application, 'MO')
    return practitioner


def test_a_search_result_lists_each_state_a_holder_has_a_privilege_in_once_in_order_of_name(
    client, route_db_session
):
    practitioner = run_on_app_event_loop(
        client,
        partial(_make_holder_with_two_oklahoma_privileges_and_one_missouri, route_db_session),
    )

    found = _search_privilege_holders(
        client, first_name=_FIRST_NAME, last_name=practitioner.legal_last_name
    )

    assert found == [
        _search_result_for_kansas_pa_with_oklahoma_privilege(practitioner)
        | {'privilege_states': [_MISSOURI, _OKLAHOMA]}
    ]


def test_getting_a_holder_lists_every_privilege_in_order_of_state_name(client, route_db_session):
    practitioner = run_on_app_event_loop(
        client,
        partial(_make_holder_with_two_oklahoma_privileges_and_one_missouri, route_db_session),
    )

    privileges = _get_privilege_holder(client, practitioner)['privileges']

    assert [privilege['state'] for privilege in privileges] == [_MISSOURI, _OKLAHOMA, _OKLAHOMA]


_NAMES_TOGETHER_OR_NUMBER_ALONE_RESPONSE_BODY = {
    'code': 'VALIDATION_ERROR',
    'details': ['query: search by first_name and last_name together, or by privilege_number alone'],
}


@pytest.mark.parametrize(
    'params',
    [
        {},
        {'last_name': 'Morgan'},
        {'first_name': 'Pat'},
        {'first_name': '  ', 'last_name': 'Morgan'},
    ],
    ids=['no_parameters', 'last_name_only', 'first_name_only', 'blank_first_name'],
)
def test_search_requires_first_and_last_name(client, params):
    response = client.get(_PRIVILEGE_HOLDERS_ENDPOINT, params=params)

    assert response.status_code == 422
    assert response.json() == _NAMES_TOGETHER_OR_NUMBER_ALONE_RESPONSE_BODY


@pytest.mark.parametrize(
    'params',
    [
        {'first_name': 'Pat', 'last_name': 'Morgan', 'privilege_number': 'PA-OK-000123'},
        {'last_name': 'Morgan', 'privilege_number': 'PA-OK-000123'},
    ],
    ids=['both_names_and_a_number', 'last_name_and_a_number'],
)
def test_search_rejects_a_privilege_number_together_with_a_name(client, params):
    response = client.get(_PRIVILEGE_HOLDERS_ENDPOINT, params=params)

    assert response.status_code == 422
    assert response.json() == _NAMES_TOGETHER_OR_NUMBER_ALONE_RESPONSE_BODY


def test_search_rejects_a_parameter_it_does_not_take(client):
    response = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT,
        params={'first_name': 'Pat', 'last_name': 'Morgan', 'state': 'OK'},
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['query.state: unknown parameter'],
    }


def test_search_accepts_a_name_of_100_characters_and_rejects_one_of_101(client):
    accepted = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT, params={'first_name': 'P' * 100, 'last_name': 'Morgan'}
    )
    rejected = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT, params={'first_name': 'P' * 101, 'last_name': 'Morgan'}
    )

    assert (accepted.status_code, accepted.json()) == (
        200,
        {'data': [], 'page': {'number': 1, 'size': 25, 'total': 0}},
    )
    assert rejected.status_code == 422
    assert rejected.json() == {
        'code': 'VALIDATION_ERROR',
        'details': ['query.first_name: String should have at most 100 characters'],
    }


@pytest.mark.parametrize(
    'privilege_number',
    ['OK-000123', 'PA-OK-123'],
    ids=['no_pa_prefix', 'fewer_than_six_digits'],
)
def test_search_rejects_a_privilege_number_in_the_wrong_form(client, privilege_number):
    response = client.get(
        _PRIVILEGE_HOLDERS_ENDPOINT, params={'privilege_number': privilege_number}
    )

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': [
            "query.privilege_number: String should match pattern '^[Pp][Aa]-[A-Za-z]{2}-\\d{6,}$'"
        ],
    }


def test_getting_a_holder_by_an_id_that_is_not_a_uuid_returns_422(client):
    response = client.get(f'{_PRIVILEGE_HOLDERS_ENDPOINT}/not-an-id')

    assert response.status_code == 422
    assert response.json() == {
        'code': 'VALIDATION_ERROR',
        'details': [
            'path.holder_id: Input should be a valid UUID, invalid character: expected an '
            'optional prefix of `urn:uuid:` followed by [0-9a-fA-F-], found `n` at 1'
        ],
    }


def test_a_search_logs_the_kind_of_search_and_number_of_results_but_not_the_name_searched_for(
    client, route_db_session, caplog
):
    practitioner, _, _ = run_on_app_event_loop(
        client, partial(_make_kansas_pa_with_oklahoma_privilege, route_db_session)
    )
    last_name = practitioner.legal_last_name
    assert last_name is not None

    with caplog.at_level(logging.INFO, logger='licensing_api.routes.public_verification'):
        _search_privilege_holders(client, first_name=_FIRST_NAME, last_name=last_name)

    (record,) = [r for r in caplog.records if r.name == 'licensing_api.routes.public_verification']
    assert (record.mode, record.results) == ('name', 1)
    assert last_name not in str(record.__dict__)
