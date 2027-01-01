"""A state's staff record a qualifying license and read it back with its history."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.days import get_compact_today
from tests.conftest import AuthHeaderBuilder
from tests.factories import make_practitioner
from tests.route_helpers import (
    make_state_staff_with_grants,
    run_on_app_event_loop,
    set_state_columns,
)

_KS_QUALIFYING_LICENSES_ENDPOINT = '/api/states/KS/qualifying-licenses'
# The expiry is later than any day these tests run, so the license is in effect.
_ACTIVE_LICENSE_REQUEST_BODY = {
    'license_number': 'PA-000123',
    'state_reported_status': 'active',
    'status_effective_on': '2024-01-01',
    'issued_on': '2024-01-01',
    'expires_on': '2099-12-31',
    'is_unrestricted': True,
}
# What the routes return for _ACTIVE_LICENSE_REQUEST_BODY recorded in Kansas and matched to no
# PA, apart from the license's ``id``.
_RECORDED_KS_LICENSE_WITHOUT_ITS_ID = _ACTIVE_LICENSE_REQUEST_BODY | {
    'state_code': 'KS',
    'source': 'manual',
    'status': 'active',
    'practitioner_id': None,
    'verified_at': None,
}
_NO_WRITE_PERMISSION_RESPONSE_BODY = {
    'code': 'FORBIDDEN',
    'details': ['You need the write permission'],
}


@pytest.fixture
def ks_staff_with_write_grant_email(
    client: TestClient, route_db_session: AsyncSession, ks_and_ok_live_members: None
) -> str:
    return make_state_staff_with_grants(client, route_db_session, 'KS', ['write']).email


@pytest.fixture
def ok_staff_with_write_grant_email(
    client: TestClient, route_db_session: AsyncSession, ks_and_ok_live_members: None
) -> str:
    return make_state_staff_with_grants(client, route_db_session, 'OK', ['write']).email


@pytest.fixture
def ks_staff_with_read_private_grant_email(
    client: TestClient, route_db_session: AsyncSession, ks_and_ok_live_members: None
) -> str:
    return make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private']).email


def _put_qualifying_license(
    client: TestClient,
    auth_header: AuthHeaderBuilder,
    email: str,
    request_body: dict[str, Any],
    endpoint: str = _KS_QUALIFYING_LICENSES_ENDPOINT,
) -> httpx.Response:
    """Record a license as the staff user with ``email``, in Kansas unless ``endpoint`` names another state."""
    return client.put(endpoint, json=request_body, headers=auth_header(email))


def test_recording_a_new_license_matching_one_pa_returns_it_linked_and_active(
    client, auth_header, route_db_session, ks_staff_with_write_grant_email
):
    pa = run_on_app_event_loop(
        client, lambda: make_practitioner(route_db_session, npi='1234567890')
    )

    response = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | {'match': {'npi': '1234567890'}},
    )

    assert response.status_code == 200
    body = response.json()['data']
    license_id = body['license'].pop('id')
    assert license_id
    assert body == {
        'license': _RECORDED_KS_LICENSE_WITHOUT_ITS_ID | {'practitioner_id': str(pa.public_id)},
        'created': True,
        'linked_by_this_write': True,
    }


def test_a_license_whose_expiry_moves_later_shows_a_renewal_in_its_history(
    client, auth_header, ks_staff_with_write_grant_email
):
    first_write = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | {'expires_on': '2098-12-31'},
    )
    license_id = first_write.json()['data']['license']['id']
    _put_qualifying_license(
        client, auth_header, ks_staff_with_write_grant_email, _ACTIVE_LICENSE_REQUEST_BODY
    )

    response = client.get(
        f'{_KS_QUALIFYING_LICENSES_ENDPOINT}/{license_id}',
        headers=auth_header(ks_staff_with_write_grant_email),
    )

    assert response.status_code == 200
    history = response.json()['data']['history']
    assert [(entry['changes'], entry['changed_fields']) for entry in history] == [
        (['renewal'], ['expires_on']),
        (
            ['other'],
            [
                'expires_on',
                'is_unrestricted',
                'issued_on',
                'license_number',
                'source',
                'state_code',
                'state_reported_status',
                'status_effective_on',
            ],
        ),
    ]


def test_a_license_that_expired_yesterday_has_the_status_expired(
    client, auth_header, route_db_session, ks_staff_with_write_grant_email
):
    yesterday = run_on_app_event_loop(
        client, lambda: get_compact_today(route_db_session)
    ) - timedelta(days=1)

    response = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | {'expires_on': yesterday.isoformat()},
    )

    license = response.json()['data']['license']
    del license['id']
    # The state still reports the license as active; ``status`` is what the system works out.
    assert license == _RECORDED_KS_LICENSE_WITHOUT_ITS_ID | {
        'expires_on': yesterday.isoformat(),
        'status': 'expired',
    }


def test_a_later_write_that_links_the_license_shows_the_link_in_its_history(
    client, auth_header, route_db_session, ks_staff_with_write_grant_email
):
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='1234567890'))
    first_write = _put_qualifying_license(
        client, auth_header, ks_staff_with_write_grant_email, _ACTIVE_LICENSE_REQUEST_BODY
    )
    license_id = first_write.json()['data']['license']['id']
    _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | {'match': {'npi': '1234567890'}},
    )

    response = client.get(
        f'{_KS_QUALIFYING_LICENSES_ENDPOINT}/{license_id}',
        headers=auth_header(ks_staff_with_write_grant_email),
    )

    newest = response.json()['data']['history'][0]
    del newest['changed_at']
    assert newest == {'changes': ['other'], 'changed_fields': ['practitioner_id']}


def test_a_write_naming_another_pa_returns_409_and_saves_nothing(
    client, auth_header, route_db_session, ks_staff_with_write_grant_email
):
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='1111111111'))
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='2222222222'))
    first_write = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | {'match': {'npi': '1111111111'}},
    )
    first_license = first_write.json()['data']['license']

    response = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY
        | {'state_reported_status': 'terminated', 'match': {'npi': '2222222222'}},
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'LINKED_TO_ANOTHER_PA',
            'details': ['This license is linked to another PA; check who it belongs to'],
        },
    )
    read_response = client.get(
        f'{_KS_QUALIFYING_LICENSES_ENDPOINT}/{first_license["id"]}',
        headers=auth_header(ks_staff_with_write_grant_email),
    )
    saved_license = read_response.json()['data']
    del saved_license['history']
    assert saved_license == first_license


def test_recording_in_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session
):
    set_state_columns(client, route_db_session, ['WY'], is_member=False, is_live=False)
    wy_staff_with_write_grant_email = make_state_staff_with_grants(
        client, route_db_session, 'WY', ['write']
    ).email

    response = _put_qualifying_license(
        client,
        auth_header,
        wy_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY,
        endpoint='/api/states/WY/qualifying-licenses',
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: WY']},
    )


def test_recording_in_another_state_returns_403(
    client, auth_header, ok_staff_with_write_grant_email
):
    response = _put_qualifying_license(
        client, auth_header, ok_staff_with_write_grant_email, _ACTIVE_LICENSE_REQUEST_BODY
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You have no access to KS']},
    )


def test_reading_another_states_license_returns_404(
    client, auth_header, ks_staff_with_write_grant_email, ok_staff_with_write_grant_email
):
    ok_endpoint = '/api/states/OK/qualifying-licenses'
    recorded_in_ok = _put_qualifying_license(
        client,
        auth_header,
        ok_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY,
        endpoint=ok_endpoint,
    )
    ok_license_id = recorded_in_ok.json()['data']['license']['id']

    response = client.get(
        f'{_KS_QUALIFYING_LICENSES_ENDPOINT}/{ok_license_id}',
        headers=auth_header(ks_staff_with_write_grant_email),
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such license in this state']},
    )


def test_recording_a_license_without_the_write_grant_returns_403(
    client, auth_header, ks_staff_with_read_private_grant_email
):
    response = _put_qualifying_license(
        client, auth_header, ks_staff_with_read_private_grant_email, _ACTIVE_LICENSE_REQUEST_BODY
    )

    assert (response.status_code, response.json()) == (403, _NO_WRITE_PERMISSION_RESPONSE_BODY)


def test_reading_a_license_without_the_write_grant_returns_403(
    client, auth_header, ks_staff_with_read_private_grant_email
):
    # The all-zero ID matches no license: the missing grant is refused before the license is
    # looked up.
    response = client.get(
        f'{_KS_QUALIFYING_LICENSES_ENDPOINT}/00000000-0000-0000-0000-000000000000',
        headers=auth_header(ks_staff_with_read_private_grant_email),
    )

    assert (response.status_code, response.json()) == (403, _NO_WRITE_PERMISSION_RESPONSE_BODY)


@pytest.mark.parametrize(
    ('invalid_change', 'message'),
    [
        (
            {'issued_on': '2028-01-01', 'expires_on': '2027-12-31'},
            'body: Value error, issued_on must be on or before expires_on',
        ),
        ({'match': {'npi': '123'}}, "body.match.npi: String should match pattern '^\\d{10}$'"),
        ({'license_number': '  '}, 'body.license_number: String should have at least 1 character'),
        (
            {'state_reported_status': 'suspended'},
            "body.state_reported_status: Input should be 'active', 'expired', 'lapsed', "
            "'inactive' or 'terminated'",
        ),
        ({'unknown': True}, 'body.unknown: Extra inputs are not permitted'),
    ],
    ids=[
        'issued_after_expiry',
        'npi_shorter_than_ten_digits',
        'blank_license_number',
        'unknown_state_reported_status',
        'unknown_field',
    ],
)
def test_an_invalid_license_returns_422(
    client, auth_header, ks_staff_with_write_grant_email, invalid_change, message
):
    response = _put_qualifying_license(
        client,
        auth_header,
        ks_staff_with_write_grant_email,
        _ACTIVE_LICENSE_REQUEST_BODY | invalid_change,
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [message]},
    )
