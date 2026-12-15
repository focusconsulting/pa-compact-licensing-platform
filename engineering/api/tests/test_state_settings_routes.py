"""A state's settings, which its administrator saves, and the contacts directory that state staff
and the Commission read."""

from datetime import date

import pytest
from sqlalchemy import update
from sqlmodel import col, select

from licensing_api.config import UserPool
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.history import FeeHistory, StateContactHistory, StateHistory
from licensing_api.repo.state import State
from licensing_api.repo.state_contact import ContactPurpose, StateContact
from licensing_api.repo.user import User
from tests.factories import make_practitioner, make_state_contact, make_user

_KS_SETTINGS_ENDPOINT = '/api/states/KS/settings'
_KS_SETTINGS_FORM = {
    'privilege_fee_cents': 10000,
    'jurisprudence_requirement': 'attestation',
    'supervision_agreement_requirement': 'none',
    'prescriptive_authority_requirement': 'proof_upload',
    'other_compliance_requirement': 'none',
    'practice_requirements_url': 'https://ks.example/pa-practice',
    'applications_emails': ['licensing@ks.example'],
    'privileges_emails': ['privileges@ks.example', 'second@ks.example'],
    'discipline_emails': [],
    'administrator': {'name': 'Kai Kansas', 'email': 'kai@ks.example', 'phone': '555-0100'},
}
# The state form with what only the Commission sets: here, a state that is not a member.
_COMMISSION_FORM = _KS_SETTINGS_FORM | {
    'member_effective_on': None,
    'can_be_sql': False,
    'can_be_sql_note': None,
}


def _run_on_app_event_loop(client, coroutine_function):
    return client.portal.call(coroutine_function)


def _set_state(client, session, code, **values):
    async def _update_state_columns():
        await session.execute(update(State).where(col(State.code) == code).values(**values))

    _run_on_app_event_loop(client, _update_state_columns)


@pytest.fixture
def ks_and_ok_live_members(client, route_db_session):
    """Kansas and Oklahoma live members, which can be states of qualifying license; Nebraska not a member."""
    for code in ('KS', 'OK'):
        _set_state(
            client,
            route_db_session,
            code,
            is_member=True,
            member_effective_on=date(2026, 1, 1),
            is_live=True,
            can_be_sql=True,
        )


@pytest.fixture
def ks_admin(client, route_db_session, ks_and_ok_live_members):
    user = _run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'KS': ['admin']}
        ),
    )
    return user.email


@pytest.fixture
def commission(client, route_db_session):
    return _run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='compact_admin')
    ).email


def _fetch_event_types(client, session, *types: EventType) -> list[str]:
    async def _fetch():
        statement = (
            select(DomainEvent.type)
            .where(col(DomainEvent.type).in_(types))
            .order_by(col(DomainEvent.id))
        )
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def _fetch_rows(client, session, statement):
    async def _fetch():
        session.expunge_all()
        return list((await session.scalars(statement)).all())

    return _run_on_app_event_loop(client, _fetch)


def _fetch_contact_rows(client, session, code='KS') -> list[tuple[str, str, bool]]:
    rows = _fetch_rows(
        client,
        session,
        select(StateContact)
        .where(col(StateContact.state_code) == code)
        .order_by(col(StateContact.purpose), col(StateContact.email)),
    )
    return [(row.purpose, row.email, row.retired_at is None) for row in rows]


# A state's administrator


# Kansas's standing as the ks_and_ok_live_members fixture sets it; only the Commission changes it.
_KS_STATUS = {
    'code': 'KS',
    'name': 'Kansas',
    'is_member': True,
    'member_effective_on': '2026-01-01',
    'is_live': True,
    'can_be_sql': True,
    'can_be_sql_note': None,
}


def test_saving_settings_returns_them_as_reading_them_does(client, auth_header, ks_admin):
    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin)
    )

    assert response.status_code == 200
    assert response.json()['data'] == {'status': _KS_STATUS, **_KS_SETTINGS_FORM}
    read = client.get(_KS_SETTINGS_ENDPOINT, headers=auth_header(ks_admin))
    assert read.json()['data'] == response.json()['data']


def test_saving_settings_records_one_event_and_the_changed_columns(
    client, auth_header, route_db_session, ks_admin
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))

    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]
    history = _fetch_rows(
        client, route_db_session, select(StateHistory).where(col(StateHistory.state_code) == 'KS')
    )
    assert history[-1].updated == {
        'jurisprudence_requirement': 'attestation',
        'prescriptive_authority_requirement': 'proof_upload',
        'practice_requirements_url': 'https://ks.example/pa-practice',
    }


def test_saving_the_same_settings_again_records_nothing(
    client, auth_header, route_db_session, ks_admin
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin)
    )

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


def test_saving_the_same_settings_in_another_order_with_no_fee_records_nothing(
    client, auth_header, route_db_session, ks_admin
):
    # Each address is stored once and in no order, and an empty fee keeps the fee in force, so
    # this form asks for exactly what is stored.
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))
    reordered = _KS_SETTINGS_FORM | {
        'privilege_fee_cents': None,
        'privileges_emails': ['second@ks.example', 'PRIVILEGES@ks.example', 'second@ks.example'],
    }

    response = client.put(_KS_SETTINGS_ENDPOINT, json=reordered, headers=auth_header(ks_admin))

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


_NO_ACCESS_TO_OK = {'code': 'FORBIDDEN', 'details': ['You have no access to OK']}


def test_reading_another_state_s_settings_returns_403(client, auth_header, ks_admin):
    response = client.get('/api/states/OK/settings', headers=auth_header(ks_admin))

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK)


def test_saving_another_state_s_settings_returns_403(client, auth_header, ks_admin):
    response = client.put(
        '/api/states/OK/settings', json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin)
    )

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK)


def test_state_staff_without_the_admin_permission_cannot_change_settings(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    staff = _run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_staff', state_code='KS', permissions={'KS': ['write']}
        ),
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(staff.email)
    )

    assert (response.status_code, response.json()['code']) == (403, 'FORBIDDEN')


def test_settings_for_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session
):
    admin = _run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='NE', permissions={'NE': ['admin']}
        ),
    )

    response = client.get('/api/states/NE/settings', headers=auth_header(admin.email))

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: NE']},
    )


def test_settings_for_an_unknown_state_code_returns_404(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    admin = _run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'ZZ': ['admin']}
        ),
    )

    response = client.get('/api/states/ZZ/settings', headers=auth_header(admin.email))

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: ZZ']},
    )


@pytest.mark.parametrize('left_out', ['administrator', 'applications_emails'])
def test_a_form_with_a_field_left_out_is_rejected_and_keeps_the_contacts(
    client, auth_header, route_db_session, ks_admin, left_out
):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    before = _fetch_contact_rows(client, route_db_session)
    form = {name: value for name, value in _KS_SETTINGS_FORM.items() if name != left_out}

    response = client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=headers)

    assert (response.status_code, response.json()['code']) == (422, 'VALIDATION_ERROR')
    assert _fetch_contact_rows(client, route_db_session) == before


@pytest.mark.parametrize(
    'change',
    [
        {'practice_requirements_url': 'http://ks.example/pa-practice'},
        {'applications_emails': ['not-an-address']},
        {'privilege_fee_cents': -1},
        {'jurisprudence_requirement': 'exam'},
        {'administrator': {'name': '', 'email': 'kai@ks.example'}},
        {'unknown': 'field'},
    ],
    ids=['http_link', 'bad_address', 'negative_fee', 'unknown_proof', 'unnamed_contact', 'extra'],
)
def test_an_invalid_form_returns_422(client, auth_header, ks_admin, change):
    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | change, headers=auth_header(ks_admin)
    )

    assert (response.status_code, response.json()['code']) == (422, 'VALIDATION_ERROR')


# Fees


def test_a_new_fee_is_a_new_row_from_today_and_earlier_fees_are_kept(
    client, auth_header, route_db_session, ks_admin
):
    async def _earlier_fee():
        route_db_session.add(
            Fee(
                state_code='KS',
                fee_type=FeeType.PRIVILEGE,
                amount_cents=5000,
                effective_from=date(2026, 1, 1),
                created_by=1,
            )
        )
        await route_db_session.flush()

    _run_on_app_event_loop(client, _earlier_fee)

    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))

    fees = _fetch_rows(
        client,
        route_db_session,
        select(Fee).where(col(Fee.state_code) == 'KS').order_by(col(Fee.effective_from)),
    )
    assert [fee.amount_cents for fee in fees] == [5000, 10000]
    assert fees[0].effective_from == date(2026, 1, 1)


def test_a_second_fee_change_the_same_day_updates_that_day_s_row(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privilege_fee_cents': 12500},
        headers=headers,
    )

    assert response.json()['data']['privilege_fee_cents'] == 12500
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS'))
    assert [fee.amount_cents for fee in fees] == [12500]
    history = _fetch_rows(
        client, route_db_session, select(FeeHistory).where(col(FeeHistory.entity_id) == fees[0].id)
    )
    assert [row.updated['amount_cents'] for row in history] == [10000, 12500]


def test_saving_other_changes_without_a_fee_leaves_the_fee_as_it_is(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    # The discipline list changes too, so the save runs rather than finding nothing to change.
    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM
        | {'privilege_fee_cents': None, 'discipline_emails': ['enforcement@ks.example']},
        headers=headers,
    )

    assert response.json()['data']['privilege_fee_cents'] == 10000
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS'))
    assert [fee.amount_cents for fee in fees] == [10000]


# Email lists and the contact for other states


def test_saving_a_list_retires_addresses_left_out_and_brings_back_one_added_again(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['privileges@ks.example']},
        headers=headers,
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['SECOND@ks.example', 'second@ks.example']},
        headers=headers,
    )

    assert response.json()['data']['privileges_emails'] == ['second@ks.example']
    privileges = [c for c in _fetch_contact_rows(client, route_db_session) if c[0] == 'privileges']
    assert privileges == [
        ('privileges', 'privileges@ks.example', False),
        ('privileges', 'second@ks.example', True),
    ]
    history = _fetch_rows(client, route_db_session, select(StateContactHistory))
    brought_back = [row for row in history if row.removed is not None]
    assert [list(row.removed) for row in brought_back] == [['retired_at']]


def test_a_stored_address_in_capitals_is_kept_rather_than_added_again(
    client, auth_header, route_db_session, ks_admin
):
    async def _stored_in_capitals():
        await make_state_contact(
            route_db_session, 'KS', ContactPurpose.APPLICATIONS, 'Licensing@KS.example'
        )
        route_db_session.add(
            StateContact(
                state_code='KS',
                purpose=ContactPurpose.ADMINISTRATOR,
                email='Kai@KS.example',
                name='Kai Kansas',
                created_by=1,
            )
        )
        await route_db_session.flush()

    _run_on_app_event_loop(client, _stored_in_capitals)

    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))

    contacts = _fetch_contact_rows(client, route_db_session)
    assert [c for c in contacts if c[0] in ('applications', 'administrator')] == [
        ('administrator', 'Kai@KS.example', True),
        ('applications', 'Licensing@KS.example', True),
    ]


def test_changing_the_contact_retires_the_old_one_and_reuses_a_returning_address(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    new = {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | {'administrator': new}, headers=headers
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'administrator': {'name': 'Kai K.', 'email': 'kai@ks.example'}},
        headers=headers,
    )

    assert response.json()['data']['administrator'] == {
        'name': 'Kai K.',
        'email': 'kai@ks.example',
        'phone': None,
    }
    administrators = [
        c for c in _fetch_contact_rows(client, route_db_session) if c[0] == 'administrator'
    ]
    assert administrators == [
        ('administrator', 'kai@ks.example', True),
        ('administrator', 'kim@ks.example', False),
    ]


def test_removing_the_contact_retires_it(client, auth_header, route_db_session, ks_admin):
    headers = auth_header(ks_admin)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | {'administrator': None}, headers=headers
    )

    assert response.json()['data']['administrator'] is None
    assert ('administrator', 'kai@ks.example', False) in _fetch_contact_rows(
        client, route_db_session
    )


def test_saving_with_no_contact_when_there_is_none_changes_nothing(
    client, auth_header, route_db_session, ks_admin
):
    form = _KS_SETTINGS_FORM | {'administrator': None}
    client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=auth_header(ks_admin))

    client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=auth_header(ks_admin))

    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


# The contacts directory


def test_state_staff_and_the_commission_see_every_member_state_s_contact(
    client, auth_header, route_db_session, ks_admin, commission
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))
    staff = _run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='OK')
    )

    for_state = client.get('/api/states/OK/member-contacts', headers=auth_header(staff.email))
    for_commission = client.get('/api/commission/member-contacts', headers=auth_header(commission))

    assert for_state.status_code == for_commission.status_code == 200
    assert for_state.json()['data'] == for_commission.json()['data']
    assert for_state.json()['data'] == [
        {
            'state_code': 'KS',
            'state_name': 'Kansas',
            'contact': {'name': 'Kai Kansas', 'email': 'kai@ks.example', 'phone': '555-0100'},
        },
        {'state_code': 'OK', 'state_name': 'Oklahoma', 'contact': None},
    ]


def test_commission_staff_see_every_member_state_s_contact(
    client, auth_header, route_db_session, ks_admin
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin))
    commission = _run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='compact_admin')
    )

    response = client.get('/api/commission/member-contacts', headers=auth_header(commission.email))

    assert response.status_code == 200
    assert response.json()['data'] == [
        {
            'state_code': 'KS',
            'state_name': 'Kansas',
            'contact': {'name': 'Kai Kansas', 'email': 'kai@ks.example', 'phone': '555-0100'},
        },
        {'state_code': 'OK', 'state_name': 'Oklahoma', 'contact': None},
    ]


def test_state_staff_using_the_commission_s_contacts_directory_returns_403(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    staff = _run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='KS')
    )

    response = client.get('/api/commission/member-contacts', headers=auth_header(staff.email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the compact_admin permission']},
    )


def test_the_contacts_directory_for_staff_in_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    staff = _run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='NE')
    )

    response = client.get('/api/states/NE/member-contacts', headers=auth_header(staff.email))

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: NE']},
    )


@pytest.mark.parametrize(
    ('path', 'refusal'),
    [
        ('/api/states/KS/member-contacts', 'You have no access to KS'),
        ('/api/commission/member-contacts', 'You need the compact_admin permission'),
    ],
    ids=['state_directory', 'commission_directory'],
)
def test_a_pa_reading_the_contacts_directory_returns_403(
    client, auth_header, route_db_session, ks_and_ok_live_members, path, refusal
):
    practitioner = _run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))
    user = _run_on_app_event_loop(client, lambda: route_db_session.get(User, practitioner.user_id))

    response = client.get(path, headers=auth_header(user.email, UserPool.PA))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': [refusal]},
    )


@pytest.mark.parametrize(
    'path',
    ['/api/states/KS/member-contacts', '/api/commission/member-contacts'],
    ids=['state_directory', 'commission_directory'],
)
def test_reading_the_contacts_directory_without_signing_in_returns_401(
    client, ks_and_ok_live_members, path
):
    response = client.get(path)

    assert (response.status_code, response.json()) == (
        401,
        {'code': 'HTTP_ERROR', 'details': ['Not authenticated']},
    )


# The Commission


def test_the_commission_fee_is_zero_until_set_and_lists_every_state(
    client, auth_header, commission
):
    response = client.get('/api/commission/settings', headers=auth_header(commission))

    data = response.json()['data']
    assert data['compact_fee_cents'] == 0
    assert len(data['states']) == 56


def test_the_commission_saves_its_fee_once_per_change(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)

    first = client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)
    client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)

    assert first.json()['data']['compact_fee_cents'] == 1000
    assert _fetch_event_types(client, route_db_session, EventType.COMPACT_FEE_SET) == [
        'compact.fee_set'
    ]
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None)))
    assert [(fee.fee_type, fee.amount_cents) for fee in fees] == [('privilege', 1000)]


def test_the_commission_adds_a_member_and_makes_it_live(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _COMMISSION_FORM | {'member_effective_on': '2026-03-01', 'can_be_sql': True}

    saved = client.put('/api/commission/states/NE', json=form, headers=headers)
    live = client.post('/api/commission/states/NE/go-live', headers=headers)
    again = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert saved.json()['data']['status']['is_member'] is True
    assert saved.json()['data']['status']['member_effective_on'] == '2026-03-01'
    assert live.json()['data']['status']['is_live'] is True
    assert (again.status_code, again.json()['code']) == (409, 'INVALID_TRANSITION')
    assert _fetch_event_types(
        client, route_db_session, EventType.STATE_CONFIGURED, EventType.STATE_WENT_LIVE
    ) == ['state.configured', 'state.went_live']
    response = client.get('/api/commission/states/NE', headers=headers)
    assert response.json()['data']['status']['is_live'] is True


def test_the_commission_saving_the_same_form_again_records_nothing(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _COMMISSION_FORM | {'member_effective_on': '2026-03-01', 'can_be_sql_note': 'x'}
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.put('/api/commission/states/NE', json=form, headers=headers)

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


def test_the_commission_adds_a_member_before_the_state_sets_its_fee(
    client, auth_header, route_db_session, commission
):
    form = _COMMISSION_FORM | {'privilege_fee_cents': None, 'member_effective_on': '2026-03-01'}

    response = client.put('/api/commission/states/NE', json=form, headers=auth_header(commission))

    assert response.json()['data']['privilege_fee_cents'] is None
    assert (
        _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'NE')) == []
    )


def test_a_state_that_is_not_a_member_cannot_go_live(client, auth_header, commission):
    response = client.post('/api/commission/states/NE/go-live', headers=auth_header(commission))

    assert (response.status_code, response.json()['code']) == (409, 'INVALID_TRANSITION')


@pytest.mark.parametrize(
    ('state', 'membership', 'message'),
    [
        ('KS', {'member_effective_on': None}, 'Kansas is live, so it stays a member'),
        (
            'KS',
            {'member_effective_on': '2026-01-01', 'can_be_sql': False},
            'Kansas is live, so it stays a state of qualifying license',
        ),
    ],
    ids=['live_state_stays_a_member', 'live_state_stays_a_state_of_qualifying_license'],
)
def test_the_commission_cannot_set_a_standing_the_compact_does_not_allow(
    client, auth_header, ks_and_ok_live_members, commission, state, membership, message
):
    response = client.put(
        f'/api/commission/states/{state}',
        json=_COMMISSION_FORM | membership,
        headers=auth_header(commission),
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'INVALID_TRANSITION', 'details': [message]}


def test_the_note_is_cleared_once_a_state_can_be_a_state_of_qualifying_license(
    client, auth_header, ks_and_ok_live_members, commission
):
    headers = auth_header(commission)
    standing = {'member_effective_on': '2026-01-01', 'can_be_sql': False}
    not_yet = client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_FORM | standing | {'can_be_sql_note': 'Background check not in place'},
        headers=headers,
    )

    accepting = client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_FORM | standing | {'can_be_sql': True, 'can_be_sql_note': 'x'},
        headers=headers,
    )

    assert not_yet.json()['data']['status']['can_be_sql_note'] == ('Background check not in place')
    assert accepting.json()['data']['status']['can_be_sql'] is True
    assert accepting.json()['data']['status']['can_be_sql_note'] is None


def test_an_unknown_state_is_not_found(client, auth_header, commission):
    response = client.get('/api/commission/states/ZZ', headers=auth_header(commission))

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such state: ZZ']}


@pytest.mark.parametrize('left_out', ['member_effective_on', 'can_be_sql', 'can_be_sql_note'])
def test_a_commission_form_with_a_standing_field_left_out_is_rejected(
    client, auth_header, ks_and_ok_live_members, commission, left_out
):
    live_member = _COMMISSION_FORM | {
        'member_effective_on': '2026-01-01',
        'can_be_sql': True,
    }
    form = {name: value for name, value in live_member.items() if name != left_out}

    response = client.put('/api/commission/states/KS', json=form, headers=auth_header(commission))

    assert (response.status_code, response.json()['code']) == (422, 'VALIDATION_ERROR')
    status = client.get('/api/commission/states/KS', headers=auth_header(commission))
    assert status.json()['data']['status']['is_member'] is True
    assert status.json()['data']['status']['can_be_sql'] is True


def test_a_state_cannot_go_live_before_its_membership_starts(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _COMMISSION_FORM | {'member_effective_on': '2099-01-01'}
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert response.status_code == 409
    assert response.json()['details'] == ['Nebraska cannot go live before its membership starts']
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_a_state_that_cannot_be_a_state_of_qualifying_license_going_live_returns_409(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _COMMISSION_FORM | {
        'member_effective_on': '2026-03-01',
        'can_be_sql': False,
        'can_be_sql_note': 'Background check not in place',
    }
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert response.json() == {
        'code': 'INVALID_TRANSITION',
        'details': [
            'Nebraska must be able to be a state of qualifying license before it goes live'
        ],
    }
    assert response.status_code == 409
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_a_state_cannot_go_live_without_a_privilege_fee(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _COMMISSION_FORM | {
        'privilege_fee_cents': None,
        'member_effective_on': '2026-03-01',
        'can_be_sql': True,
    }
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert response.status_code == 409
    assert response.json()['details'] == ['Nebraska needs a privilege fee before it goes live']
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_the_commission_removes_a_member_that_is_not_live(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_FORM | {'member_effective_on': '2026-03-01'},
        headers=headers,
    )

    response = client.put('/api/commission/states/NE', json=_COMMISSION_FORM, headers=headers)

    assert response.status_code == 200
    assert response.json()['data']['status']['is_member'] is False


def test_saving_the_commission_fee_it_already_has_by_default_records_nothing(
    client, auth_header, route_db_session, commission
):
    response = client.put(
        '/api/commission/fee', json={'amount_cents': 0}, headers=auth_header(commission)
    )

    assert response.json()['data']['compact_fee_cents'] == 0
    assert _fetch_event_types(client, route_db_session, EventType.COMPACT_FEE_SET) == []
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None)))
    assert fees == []


def test_state_staff_cannot_use_the_commission_s_settings(client, auth_header, ks_admin):
    headers = auth_header(ks_admin)

    assert client.get('/api/commission/settings', headers=headers).status_code == 403
    assert (
        client.put('/api/commission/fee', json={'amount_cents': 0}, headers=headers).status_code
        == 403
    )
