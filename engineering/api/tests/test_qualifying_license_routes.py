"""A state's staff record a qualifying license and read it back with its history."""

from datetime import timedelta

import pytest
from sqlmodel import col, update

from licensing_api.days import get_compact_today
from licensing_api.repo.state import State
from tests.factories import make_practitioner, make_user

_KS = '/api/states/KS/qualifying-licenses'
_LICENSE = {
    'license_number': 'PA-000123',
    'state_reported_status': 'active',
    'status_effective_on': '2024-01-01',
    'issued_on': '2024-01-01',
    'expires_on': '2099-12-31',
    'is_unrestricted': True,
}
_NO_WRITE_PERMISSION = {'code': 'FORBIDDEN', 'details': ['You need the write permission']}


def _call(client, coroutine_function):
    return client.portal.call(coroutine_function)


@pytest.fixture
def members(client, route_db_session):
    """Kansas and Oklahoma as live members."""

    async def _make_kansas_and_oklahoma_members() -> None:
        await route_db_session.execute(
            update(State)
            .where(col(State.code).in_(['KS', 'OK']))
            .values(is_member=True, is_live=True, can_be_sql=True)
        )

    _call(client, _make_kansas_and_oklahoma_members)


def _make_staff(client, session, state_code, grants):
    return _call(
        client,
        lambda: make_user(
            session, role='state_staff', state_code=state_code, permissions={state_code: grants}
        ),
    ).email


@pytest.fixture
def ks_writer(client, route_db_session, members):
    return _make_staff(client, route_db_session, 'KS', ['write'])


@pytest.fixture
def ok_writer(client, route_db_session, members):
    return _make_staff(client, route_db_session, 'OK', ['write'])


def _put(client, auth_header, email, body, path=_KS):
    return client.put(path, json=body, headers=auth_header(email))


def test_recording_a_new_license_matching_one_pa_returns_it_linked_and_active(
    client, auth_header, route_db_session, ks_writer
):
    pa = _call(client, lambda: make_practitioner(route_db_session, npi='1234567890'))

    response = _put(client, auth_header, ks_writer, _LICENSE | {'match': {'npi': '1234567890'}})

    assert response.status_code == 200
    body = response.json()['data']
    license_id = body['license'].pop('id')
    assert license_id
    assert body == {
        'license': {
            'state_code': 'KS',
            'license_number': 'PA-000123',
            'state_reported_status': 'active',
            'status_effective_on': '2024-01-01',
            'issued_on': '2024-01-01',
            'expires_on': '2099-12-31',
            'is_unrestricted': True,
            'source': 'manual',
            'status': 'active',
            'practitioner_id': str(pa.public_id),
            'verified_at': None,
        },
        'created': True,
        'linked_by_this_write': True,
    }


def test_a_license_whose_expiry_moves_later_shows_a_renewal_in_its_history(
    client, auth_header, ks_writer
):
    first = _put(client, auth_header, ks_writer, _LICENSE | {'expires_on': '2098-12-31'})
    license_id = first.json()['data']['license']['id']
    _put(client, auth_header, ks_writer, _LICENSE)

    response = client.get(f'{_KS}/{license_id}', headers=auth_header(ks_writer))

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


def test_a_license_that_expired_yesterday_is_no_longer_in_effect_today(
    client, auth_header, route_db_session, ks_writer
):
    yesterday = _call(client, lambda: get_compact_today(route_db_session)) - timedelta(days=1)

    response = _put(
        client, auth_header, ks_writer, _LICENSE | {'expires_on': yesterday.isoformat()}
    )

    license = response.json()['data']['license']
    del license['id']
    assert license == {
        'state_code': 'KS',
        'license_number': 'PA-000123',
        'state_reported_status': 'active',
        'status_effective_on': '2024-01-01',
        'issued_on': '2024-01-01',
        'expires_on': yesterday.isoformat(),
        'is_unrestricted': True,
        'source': 'manual',
        'status': 'expired',
        'practitioner_id': None,
        'verified_at': None,
    }


def test_a_later_write_that_links_the_license_shows_the_link_in_its_history(
    client, auth_header, route_db_session, ks_writer
):
    _call(client, lambda: make_practitioner(route_db_session, npi='1234567890'))
    first = _put(client, auth_header, ks_writer, _LICENSE)
    license_id = first.json()['data']['license']['id']
    _put(client, auth_header, ks_writer, _LICENSE | {'match': {'npi': '1234567890'}})

    response = client.get(f'{_KS}/{license_id}', headers=auth_header(ks_writer))

    newest = response.json()['data']['history'][0]
    del newest['changed_at']
    assert newest == {'changes': ['other'], 'changed_fields': ['practitioner_id']}


def test_a_write_naming_another_pa_returns_409_and_saves_nothing(
    client, auth_header, route_db_session, ks_writer
):
    _call(client, lambda: make_practitioner(route_db_session, npi='1111111111'))
    _call(client, lambda: make_practitioner(route_db_session, npi='2222222222'))
    first = _put(client, auth_header, ks_writer, _LICENSE | {'match': {'npi': '1111111111'}})
    first_license = first.json()['data']['license']

    response = _put(
        client,
        auth_header,
        ks_writer,
        _LICENSE | {'state_reported_status': 'terminated', 'match': {'npi': '2222222222'}},
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'LINKED_TO_ANOTHER_PA',
            'details': ['This license is linked to another PA; check who it belongs to'],
        },
    )
    saved = client.get(f'{_KS}/{first_license["id"]}', headers=auth_header(ks_writer))
    saved_license = saved.json()['data']
    del saved_license['history']
    assert saved_license == first_license


def test_recording_in_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session
):
    wy_writer = _make_staff(client, route_db_session, 'WY', ['write'])

    response = _put(
        client, auth_header, wy_writer, _LICENSE, path='/api/states/WY/qualifying-licenses'
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: WY']},
    )


def test_recording_in_another_state_returns_403(client, auth_header, ok_writer):
    response = _put(client, auth_header, ok_writer, _LICENSE)

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You have no access to KS']},
    )


def test_reading_another_state_s_license_returns_404(client, auth_header, ks_writer, ok_writer):
    ok_path = '/api/states/OK/qualifying-licenses'
    created = _put(client, auth_header, ok_writer, _LICENSE, path=ok_path)
    ok_license_id = created.json()['data']['license']['id']

    response = client.get(f'{_KS}/{ok_license_id}', headers=auth_header(ks_writer))

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such license in this state']},
    )


@pytest.fixture
def ks_reader(client, route_db_session, members):
    return _make_staff(client, route_db_session, 'KS', ['read_private'])


def test_recording_a_license_without_the_write_grant_returns_403(client, auth_header, ks_reader):
    response = _put(client, auth_header, ks_reader, _LICENSE)

    assert (response.status_code, response.json()) == (403, _NO_WRITE_PERMISSION)


def test_reading_a_license_without_the_write_grant_returns_403(client, auth_header, ks_reader):
    response = client.get(
        f'{_KS}/00000000-0000-0000-0000-000000000000', headers=auth_header(ks_reader)
    )

    assert (response.status_code, response.json()) == (403, _NO_WRITE_PERMISSION)


@pytest.mark.parametrize(
    ('change', 'detail'),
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
    ids=['issued_after_expiry', 'short_npi', 'blank_number', 'unknown_status', 'unknown_field'],
)
def test_an_invalid_license_returns_422(client, auth_header, ks_writer, change, detail):
    response = _put(client, auth_header, ks_writer, _LICENSE | change)

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [detail]},
    )
