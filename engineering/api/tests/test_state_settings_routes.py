"""State and compact settings: a state's administrator, the Commission, and the contacts directory."""

from datetime import date

import pytest
from sqlalchemy import update
from sqlmodel import col, select

from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.history import FeeHistory, StateContactHistory, StateHistory
from licensing_api.repo.state import State
from licensing_api.repo.state_contact import StateContact
from licensing_api.repo.user import User
from tests.factories import make_practitioner, make_user

_KS = '/api/states/KS/settings'
_FORM = {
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


def _call(client, coroutine_function):
    return client.portal.call(coroutine_function)


def _set_state(client, session, code, **values):
    async def _go():
        await session.execute(update(State).where(col(State.code) == code).values(**values))

    _call(client, _go)


@pytest.fixture
def members(client, route_db_session):
    """Kansas and Oklahoma live members that accept applications to join; Nebraska not a member."""
    for code in ('KS', 'OK'):
        _set_state(
            client,
            route_db_session,
            code,
            is_member=True,
            member_effective_on=date(2026, 1, 1),
            is_live=True,
            accepts_sql_applications=True,
        )


@pytest.fixture
def ks_admin(client, route_db_session, members):
    user = _call(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'KS': ['admin']}
        ),
    )
    return user.email


@pytest.fixture
def commission(client, route_db_session):
    return _call(client, lambda: make_user(route_db_session, role='compact_admin')).email


def _events(client, session, *types: EventType) -> list[str]:
    async def _get():
        statement = (
            select(DomainEvent.type)
            .where(col(DomainEvent.type).in_(types))
            .order_by(col(DomainEvent.id))
        )
        return list((await session.scalars(statement)).all())

    return _call(client, _get)


def _rows(client, session, statement):
    async def _get():
        session.expunge_all()
        return list((await session.scalars(statement)).all())

    return _call(client, _get)


def _contacts(client, session, code='KS') -> list[tuple[str, str, bool]]:
    rows = _rows(
        client,
        session,
        select(StateContact)
        .where(col(StateContact.state_code) == code)
        .order_by(col(StateContact.purpose), col(StateContact.email)),
    )
    return [(row.purpose, row.email, row.retired_at is None) for row in rows]


# A state's administrator


def test_a_state_admin_saves_their_state_s_settings(
    client, auth_header, route_db_session, ks_admin
):
    response = client.put(_KS, json=_FORM, headers=auth_header(ks_admin))

    assert response.status_code == 200
    data = response.json()['data']
    assert data['privilege_fee_cents'] == 10000
    assert data['jurisprudence_requirement'] == 'attestation'
    assert data['prescriptive_authority_requirement'] == 'proof_upload'
    assert data['practice_requirements_url'] == 'https://ks.example/pa-practice'
    assert data['privileges_emails'] == ['privileges@ks.example', 'second@ks.example']
    assert data['discipline_emails'] == []
    assert data['administrator'] == {
        'name': 'Kai Kansas',
        'email': 'kai@ks.example',
        'phone': '555-0100',
    }
    assert data['status']['is_live'] is True
    assert client.get(_KS, headers=auth_header(ks_admin)).json()['data'] == data
    assert _events(client, route_db_session, EventType.STATE_CONFIGURED) == ['state.configured']
    history = _rows(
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
    client.put(_KS, json=_FORM, headers=auth_header(ks_admin))

    response = client.put(_KS, json=_FORM, headers=auth_header(ks_admin))

    assert response.status_code == 200
    assert _events(client, route_db_session, EventType.STATE_CONFIGURED) == ['state.configured']


def test_a_state_admin_cannot_see_or_change_another_state(client, auth_header, ks_admin):
    headers = auth_header(ks_admin)

    assert client.get('/api/states/OK/settings', headers=headers).status_code == 403
    assert client.put('/api/states/OK/settings', json=_FORM, headers=headers).status_code == 403


def test_state_staff_without_the_admin_permission_cannot_change_settings(
    client, auth_header, route_db_session, members
):
    staff = _call(
        client,
        lambda: make_user(
            route_db_session, role='state_staff', state_code='KS', permissions={'KS': ['write']}
        ),
    )

    response = client.put(_KS, json=_FORM, headers=auth_header(staff.email))

    assert (response.status_code, response.json()['code']) == (403, 'FORBIDDEN')


def test_a_state_that_is_not_a_member_has_no_settings_page(client, auth_header, route_db_session):
    admin = _call(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='NE', permissions={'NE': ['admin']}
        ),
    )

    response = client.get('/api/states/NE/settings', headers=auth_header(admin.email))

    assert (response.status_code, response.json()['code']) == (404, 'NOT_FOUND')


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
def test_a_form_that_does_not_validate_changes_nothing(client, auth_header, ks_admin, change):
    response = client.put(_KS, json=_FORM | change, headers=auth_header(ks_admin))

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

    _call(client, _earlier_fee)

    client.put(_KS, json=_FORM, headers=auth_header(ks_admin))

    fees = _rows(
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
    client.put(_KS, json=_FORM, headers=headers)

    response = client.put(_KS, json=_FORM | {'privilege_fee_cents': 12500}, headers=headers)

    assert response.json()['data']['privilege_fee_cents'] == 12500
    fees = _rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS'))
    assert [fee.amount_cents for fee in fees] == [12500]
    history = _rows(
        client, route_db_session, select(FeeHistory).where(col(FeeHistory.entity_id) == fees[0].id)
    )
    assert [row.updated['amount_cents'] for row in history] == [10000, 12500]


def test_saving_without_a_fee_leaves_the_fee_as_it_is(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS, json=_FORM, headers=headers)

    response = client.put(_KS, json=_FORM | {'privilege_fee_cents': None}, headers=headers)

    assert response.json()['data']['privilege_fee_cents'] == 10000
    assert len(_rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS'))) == 1


# Email lists and the contact for other states


def test_saving_a_list_retires_addresses_left_out_and_brings_back_one_added_again(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS, json=_FORM, headers=headers)
    client.put(_KS, json=_FORM | {'privileges_emails': ['privileges@ks.example']}, headers=headers)

    response = client.put(
        _KS,
        json=_FORM | {'privileges_emails': ['SECOND@ks.example', 'second@ks.example']},
        headers=headers,
    )

    assert response.json()['data']['privileges_emails'] == ['second@ks.example']
    privileges = [c for c in _contacts(client, route_db_session) if c[0] == 'privileges']
    assert privileges == [
        ('privileges', 'privileges@ks.example', False),
        ('privileges', 'second@ks.example', True),
    ]
    history = _rows(client, route_db_session, select(StateContactHistory))
    brought_back = [row for row in history if row.removed is not None]
    assert [list(row.removed) for row in brought_back] == [['retired_at']]


def test_changing_the_contact_retires_the_old_one_and_reuses_a_returning_address(
    client, auth_header, route_db_session, ks_admin
):
    headers = auth_header(ks_admin)
    client.put(_KS, json=_FORM, headers=headers)
    new = {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}
    client.put(_KS, json=_FORM | {'administrator': new}, headers=headers)

    response = client.put(
        _KS,
        json=_FORM | {'administrator': {'name': 'Kai K.', 'email': 'kai@ks.example'}},
        headers=headers,
    )

    assert response.json()['data']['administrator'] == {
        'name': 'Kai K.',
        'email': 'kai@ks.example',
        'phone': None,
    }
    administrators = [c for c in _contacts(client, route_db_session) if c[0] == 'administrator']
    assert administrators == [
        ('administrator', 'kai@ks.example', True),
        ('administrator', 'kim@ks.example', False),
    ]


def test_removing_the_contact_retires_it(client, auth_header, route_db_session, ks_admin):
    headers = auth_header(ks_admin)
    client.put(_KS, json=_FORM, headers=headers)

    response = client.put(_KS, json=_FORM | {'administrator': None}, headers=headers)

    assert response.json()['data']['administrator'] is None
    assert ('administrator', 'kai@ks.example', False) in _contacts(client, route_db_session)


def test_saving_with_no_contact_when_there_is_none_changes_nothing(
    client, auth_header, route_db_session, ks_admin
):
    form = _FORM | {'administrator': None}
    client.put(_KS, json=form, headers=auth_header(ks_admin))

    client.put(_KS, json=form, headers=auth_header(ks_admin))

    assert _events(client, route_db_session, EventType.STATE_CONFIGURED) == ['state.configured']


# The contacts directory


def test_state_staff_and_the_commission_see_every_member_state_s_contact(
    client, auth_header, route_db_session, ks_admin, commission
):
    client.put(_KS, json=_FORM, headers=auth_header(ks_admin))
    staff = _call(client, lambda: make_user(route_db_session, role='state_staff', state_code='OK'))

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


def test_staff_in_a_state_that_is_not_a_member_cannot_see_the_contacts_directory(
    client, auth_header, route_db_session, members
):
    staff = _call(client, lambda: make_user(route_db_session, role='state_staff', state_code='NE'))

    response = client.get('/api/states/NE/member-contacts', headers=auth_header(staff.email))

    assert (response.status_code, response.json()['code']) == (404, 'NOT_FOUND')


def test_a_pa_and_the_public_cannot_reach_the_contacts_directory(
    client, auth_header, route_db_session, members
):
    practitioner = _call(client, lambda: make_practitioner(route_db_session))
    pa = _call(client, lambda: route_db_session.get(User, practitioner.user_id)).email

    for path in ('/api/states/KS/member-contacts', '/api/commission/member-contacts'):
        assert client.get(path, headers=auth_header(pa)).status_code == 403
        assert client.get(path).status_code == 401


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
    assert _events(client, route_db_session, EventType.COMPACT_FEE_SET) == ['compact.fee_set']
    fees = _rows(client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None)))
    assert [(fee.fee_type, fee.amount_cents) for fee in fees] == [('privilege', 1000)]


def test_the_commission_adds_a_member_and_makes_it_live(
    client, auth_header, route_db_session, commission
):
    headers = auth_header(commission)
    form = _FORM | {'member_effective_on': '2026-03-01'}

    saved = client.put('/api/commission/states/NE', json=form, headers=headers)
    live = client.post('/api/commission/states/NE/go-live', headers=headers)
    again = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert saved.json()['data']['status']['is_member'] is True
    assert saved.json()['data']['status']['member_effective_on'] == '2026-03-01'
    assert live.json()['data']['status']['is_live'] is True
    assert (again.status_code, again.json()['code']) == (409, 'INVALID_TRANSITION')
    assert _events(
        client, route_db_session, EventType.STATE_CONFIGURED, EventType.STATE_WENT_LIVE
    ) == ['state.configured', 'state.went_live']
    response = client.get('/api/commission/states/NE', headers=headers)
    assert response.json()['data']['status']['is_live'] is True


def test_the_commission_adds_a_member_before_the_state_sets_its_fee(
    client, auth_header, route_db_session, commission
):
    form = _FORM | {'privilege_fee_cents': None, 'member_effective_on': '2026-03-01'}

    response = client.put('/api/commission/states/NE', json=form, headers=auth_header(commission))

    assert response.json()['data']['privilege_fee_cents'] is None
    assert _rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'NE')) == []


def test_a_state_that_is_not_a_member_cannot_go_live(client, auth_header, commission):
    response = client.post('/api/commission/states/NE/go-live', headers=auth_header(commission))

    assert (response.status_code, response.json()['code']) == (409, 'INVALID_TRANSITION')


@pytest.mark.parametrize(
    ('state', 'membership', 'message'),
    [
        ('KS', {'member_effective_on': None}, 'Kansas is live, so it stays a member'),
        (
            'NE',
            {'member_effective_on': '2026-03-01', 'accepts_sql_applications': True},
            'Nebraska must be live before it accepts applications to join',
        ),
    ],
    ids=['live_state_stays_a_member', 'accepts_applications_only_once_live'],
)
def test_the_commission_cannot_set_a_standing_the_compact_does_not_allow(
    client, auth_header, members, commission, state, membership, message
):
    response = client.put(
        f'/api/commission/states/{state}', json=_FORM | membership, headers=auth_header(commission)
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'INVALID_TRANSITION', 'details': [message]}


def test_the_note_goes_once_a_state_accepts_applications_to_join(
    client, auth_header, members, commission
):
    headers = auth_header(commission)
    standing = {'member_effective_on': '2026-01-01', 'accepts_sql_applications': False}
    not_yet = client.put(
        '/api/commission/states/KS',
        json=_FORM | standing | {'sql_applications_note': 'Background check not in place'},
        headers=headers,
    )

    accepting = client.put(
        '/api/commission/states/KS',
        json=_FORM | standing | {'accepts_sql_applications': True, 'sql_applications_note': 'x'},
        headers=headers,
    )

    assert not_yet.json()['data']['status']['sql_applications_note'] == (
        'Background check not in place'
    )
    assert accepting.json()['data']['status']['accepts_sql_applications'] is True
    assert accepting.json()['data']['status']['sql_applications_note'] is None


def test_an_unknown_state_is_not_found(client, auth_header, commission):
    response = client.get('/api/commission/states/ZZ', headers=auth_header(commission))

    assert (response.status_code, response.json()['code']) == (404, 'NOT_FOUND')


def test_state_staff_cannot_use_the_commission_s_settings(client, auth_header, ks_admin):
    headers = auth_header(ks_admin)

    assert client.get('/api/commission/settings', headers=headers).status_code == 403
    assert (
        client.put('/api/commission/fee', json={'amount_cents': 0}, headers=headers).status_code
        == 403
    )
