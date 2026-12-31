"""A state's staff record a qualifying license and read it back with its history."""

from datetime import timedelta
from typing import Any

import pytest

from licensing_api.days import get_compact_today
from tests.factories import make_practitioner
from tests.route_helpers import (
    make_state_staff_with_grants,
    run_on_app_event_loop,
    set_state_columns,
)

_KANSAS_LICENSES_ENDPOINT = '/api/states/KS/qualifying-licenses'
_OKLAHOMA_LICENSES_ENDPOINT = '/api/states/OK/qualifying-licenses'
# A license a state may record: active, unrestricted, and expiring on 2099-12-31.
_LICENSE_REQUEST_BODY: dict[str, Any] = {
    'license_number': 'PA-000123',
    'state_reported_status': 'active',
    'status_effective_on': '2024-01-01',
    'issued_on': '2024-01-01',
    'expires_on': '2099-12-31',
    'is_unrestricted': True,
}
# What the API returns, apart from the license's ID, once Kansas records ``_LICENSE_REQUEST_BODY``
# and the write links it to no PA.
_EXPECTED_KANSAS_LICENSE: dict[str, Any] = {
    'state_code': 'KS',
    'license_number': 'PA-000123',
    'state_reported_status': 'active',
    'status_effective_on': '2024-01-01',
    'issued_on': '2024-01-01',
    'expires_on': '2099-12-31',
    'is_unrestricted': True,
    'source': 'manual',
    'status': 'active',
    'practitioner_id': None,
    'verified_at': None,
}
_NO_WRITE_PERMISSION_RESPONSE = {'code': 'FORBIDDEN', 'details': ['You need the write permission']}


@pytest.fixture
def kansas_and_oklahoma_are_members(client, route_db_session) -> None:
    """Make Kansas and Oklahoma members of the compact that are taking applications."""
    set_state_columns(
        client, route_db_session, ['KS', 'OK'], is_member=True, is_live=True, can_be_sql=True
    )


@pytest.fixture
def ks_staff_who_may_write(client, route_db_session, kansas_and_oklahoma_are_members) -> str:
    """Return the email of a Kansas staff user who holds the write permission."""
    return make_state_staff_with_grants(client, route_db_session, 'KS', ['write']).email


@pytest.fixture
def ok_staff_who_may_write(client, route_db_session, kansas_and_oklahoma_are_members) -> str:
    """Return the email of an Oklahoma staff user who holds the write permission."""
    return make_state_staff_with_grants(client, route_db_session, 'OK', ['write']).email


@pytest.fixture
def ks_staff_with_read_private_only(
    client, route_db_session, kansas_and_oklahoma_are_members
) -> str:
    """Return the email of a Kansas staff user who may read private fields and holds no write permission."""
    return make_state_staff_with_grants(client, route_db_session, 'KS', ['read_private']).email


def _put_license(client, auth_header, email: str, endpoint: str, body: dict[str, Any]):
    """PUT ``body`` to a state's licenses at ``endpoint`` as ``email``, and return the response."""
    return client.put(endpoint, json=body, headers=auth_header(email))


def _get_license(client, auth_header, email: str, endpoint: str, license_id: str):
    """GET the license ``license_id`` from a state's licenses at ``endpoint`` as ``email``, and return the response."""
    return client.get(f'{endpoint}/{license_id}', headers=auth_header(email))


def test_recording_a_new_license_matching_one_pa_returns_it_linked_to_that_pa(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    pa = run_on_app_event_loop(
        client, lambda: make_practitioner(route_db_session, npi='1234567890')
    )

    response = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'match': {'npi': '1234567890'}},
    )

    assert response.status_code == 200, response.text
    recorded = response.json()['data']
    # The license's ID is random, so it is compared with what a read of that ID returns.
    license_id = recorded['license'].pop('id')
    assert recorded == {
        'license': _EXPECTED_KANSAS_LICENSE | {'practitioner_id': str(pa.public_id)},
        'created': True,
        'linked_by_this_write': True,
    }
    read = _get_license(
        client, auth_header, ks_staff_who_may_write, _KANSAS_LICENSES_ENDPOINT, license_id
    )
    assert read.status_code == 200, read.text
    assert read.json()['data']['id'] == license_id


def test_recording_a_license_again_with_a_later_expiry_adds_a_renewal_to_its_history(
    client, auth_header, ks_staff_who_may_write
):
    first = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'expires_on': '2098-12-31'},
    )
    license_id = first.json()['data']['license']['id']
    _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'expires_on': '2099-12-31'},
    )

    response = _get_license(
        client, auth_header, ks_staff_who_may_write, _KANSAS_LICENSES_ENDPOINT, license_id
    )

    assert response.status_code == 200, response.text
    history = response.json()['data']['history']
    # Each entry also says when the change was made, which is the time the test ran.
    for entry in history:
        del entry['changed_at']
    # The history is newest first. The first write set every field, which is labelled "other".
    assert history == [
        {'changes': ['renewal'], 'changed_fields': ['expires_on']},
        {
            'changes': ['other'],
            'changed_fields': [
                'expires_on',
                'is_unrestricted',
                'issued_on',
                'license_number',
                'source',
                'state_code',
                'state_reported_status',
                'status_effective_on',
            ],
        },
    ]


@pytest.mark.parametrize(
    ('expires_days_from_today', 'status'),
    [
        pytest.param(-1, 'expired', id='expired_yesterday'),
        pytest.param(0, 'active', id='expires_today'),
    ],
)
def test_recording_a_license_the_state_reports_active_returns_its_status_by_its_expiry_date(
    client, auth_header, route_db_session, ks_staff_who_may_write, expires_days_from_today, status
):
    """``status`` is whether the license is in effect today, which the state's ``state_reported_status`` alone does not say."""
    today = run_on_app_event_loop(client, lambda: get_compact_today(route_db_session))
    expires_on = (today + timedelta(days=expires_days_from_today)).isoformat()

    response = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'state_reported_status': 'active', 'expires_on': expires_on},
    )

    assert response.status_code == 200, response.text
    license = response.json()['data']['license']
    del license['id']
    assert license == _EXPECTED_KANSAS_LICENSE | {'expires_on': expires_on, 'status': status}


def test_recording_a_license_again_with_a_match_adds_the_link_to_the_pa_to_its_history(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='1234567890'))
    first = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY,
    )
    license_id = first.json()['data']['license']['id']
    _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'match': {'npi': '1234567890'}},
    )

    response = _get_license(
        client, auth_header, ks_staff_who_may_write, _KANSAS_LICENSES_ENDPOINT, license_id
    )

    assert response.status_code == 200, response.text
    newest_entry = response.json()['data']['history'][0]
    del newest_entry['changed_at']
    assert newest_entry == {'changes': ['other'], 'changed_fields': ['practitioner_id']}


def test_recording_a_license_with_a_match_naming_another_pa_returns_409_and_saves_nothing(
    client, auth_header, route_db_session, ks_staff_who_may_write
):
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='1111111111'))
    run_on_app_event_loop(client, lambda: make_practitioner(route_db_session, npi='2222222222'))
    first = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | {'match': {'npi': '1111111111'}},
    )
    license_linked_to_first_pa = first.json()['data']['license']

    response = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY
        | {'state_reported_status': 'terminated', 'match': {'npi': '2222222222'}},
    )

    assert response.status_code == 409
    assert response.json() == {
        'code': 'LINKED_TO_ANOTHER_PA',
        'details': ['This license is linked to another PA; check who it belongs to'],
    }
    saved = _get_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        license_linked_to_first_pa['id'],
    )
    saved_license = saved.json()['data']
    # A read also returns the license's history, which the write's response does not.
    del saved_license['history']
    assert saved_license == license_linked_to_first_pa


def test_recording_a_license_in_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session
):
    # No state is a member until a test makes it one, and this test makes none.
    wy_staff_who_may_write = make_state_staff_with_grants(
        client, route_db_session, 'WY', ['write']
    ).email

    response = _put_license(
        client,
        auth_header,
        wy_staff_who_may_write,
        '/api/states/WY/qualifying-licenses',
        _LICENSE_REQUEST_BODY,
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such member state: WY']}


def test_staff_of_another_state_recording_a_kansas_license_returns_403(
    client, auth_header, ok_staff_who_may_write
):
    response = _put_license(
        client,
        auth_header,
        ok_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY,
    )

    assert response.status_code == 403
    assert response.json() == {'code': 'FORBIDDEN', 'details': ['You have no access to KS']}


def test_reading_another_states_license_through_your_own_state_returns_404(
    client, auth_header, ks_staff_who_may_write, ok_staff_who_may_write
):
    recorded_in_oklahoma = _put_license(
        client,
        auth_header,
        ok_staff_who_may_write,
        _OKLAHOMA_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY,
    )
    oklahoma_license_id = recorded_in_oklahoma.json()['data']['license']['id']

    response = _get_license(
        client, auth_header, ks_staff_who_may_write, _KANSAS_LICENSES_ENDPOINT, oklahoma_license_id
    )

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such license in this state']}


def test_staff_without_the_write_permission_recording_a_license_returns_403(
    client, auth_header, ks_staff_with_read_private_only
):
    response = _put_license(
        client,
        auth_header,
        ks_staff_with_read_private_only,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY,
    )

    assert response.status_code == 403
    assert response.json() == _NO_WRITE_PERMISSION_RESPONSE


def test_staff_without_the_write_permission_reading_a_license_returns_403(
    client, auth_header, ks_staff_who_may_write, ks_staff_with_read_private_only
):
    recorded = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY,
    )
    license_id = recorded.json()['data']['license']['id']

    response = _get_license(
        client, auth_header, ks_staff_with_read_private_only, _KANSAS_LICENSES_ENDPOINT, license_id
    )

    assert response.status_code == 403
    assert response.json() == _NO_WRITE_PERMISSION_RESPONSE


@pytest.mark.parametrize(
    ('invalid_fields', 'detail'),
    [
        pytest.param(
            {'issued_on': '2028-01-01', 'expires_on': '2027-12-31'},
            'body: Value error, issued_on must be on or before expires_on',
            id='issued_after_it_expires',
        ),
        pytest.param(
            {'match': {'npi': '123'}},
            "body.match.npi: String should match pattern '^\\d{10}$'",
            id='an_npi_of_three_digits',
        ),
        pytest.param(
            {'license_number': '  '},
            'body.license_number: String should have at least 1 character',
            id='a_number_of_spaces_only',
        ),
        pytest.param(
            {'state_reported_status': 'suspended'},
            "body.state_reported_status: Input should be 'active', 'expired', 'lapsed', "
            "'inactive' or 'terminated'",
            id='a_status_that_is_not_one_of_the_five',
        ),
        pytest.param(
            {'unknown': True},
            'body.unknown: Extra inputs are not permitted',
            id='a_field_the_route_does_not_take',
        ),
    ],
)
def test_recording_an_invalid_license_returns_422(
    client, auth_header, ks_staff_who_may_write, invalid_fields, detail
):
    response = _put_license(
        client,
        auth_header,
        ks_staff_who_may_write,
        _KANSAS_LICENSES_ENDPOINT,
        _LICENSE_REQUEST_BODY | invalid_fields,
    )

    assert response.status_code == 422
    assert response.json() == {'code': 'VALIDATION_ERROR', 'details': [detail]}
