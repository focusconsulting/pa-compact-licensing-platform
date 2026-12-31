"""A state's settings, which its administrator saves, and the contacts directory that state staff
and the Commission read."""

from datetime import date

import pytest
from sqlmodel import col, select

from licensing_api.config import UserPool
from licensing_api.days import get_compact_today
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.history import FeeHistory, StateContactHistory, StateHistory
from licensing_api.repo.state_contact import ContactPurpose, StateContact
from licensing_api.repo.user import User
from tests.factories import make_practitioner, make_state_contact, make_user
from tests.route_helpers import run_on_app_event_loop, set_state_columns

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


@pytest.fixture
def ks_and_ok_live_members(client, route_db_session):
    """Kansas and Oklahoma live members, which can be states of qualifying license; Nebraska not a member."""
    set_state_columns(
        client,
        route_db_session,
        ['KS', 'OK'],
        is_member=True,
        member_effective_on=date(2026, 1, 1),
        is_live=True,
        can_be_sql=True,
    )


@pytest.fixture
def ks_admin_email(client, route_db_session, ks_and_ok_live_members):
    user = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'KS': ['admin']}
        ),
    )
    return user.email


@pytest.fixture
def commission_admin_email(client, route_db_session):
    return run_on_app_event_loop(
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

    return run_on_app_event_loop(client, _fetch)


def _fetch_compact_today(client, session) -> date:
    """Return the date the API takes as today, which the database gives in the compact's time zone."""
    return run_on_app_event_loop(client, lambda: get_compact_today(session))


def _fetch_rows(client, session, statement):
    async def _fetch():
        session.expunge_all()
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _fetch)


def _fetch_contact_rows(client, session, code='KS') -> list[tuple[str, str, bool]]:
    """Return each contact stored for the state as (purpose, email, whether it is still in use).

    A contact that is no longer in use is kept with the time it was retired; it is never deleted.
    """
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


def test_saving_settings_returns_them_as_reading_them_does(client, auth_header, ks_admin_email):
    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email)
    )

    assert response.status_code == 200
    assert response.json()['data'] == {'status': _KS_STATUS, **_KS_SETTINGS_FORM}
    read = client.get(_KS_SETTINGS_ENDPOINT, headers=auth_header(ks_admin_email))
    assert read.json()['data'] == response.json()['data']


def test_saving_settings_records_one_event_and_the_changed_columns(
    client, auth_header, route_db_session, ks_admin_email
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))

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
    client, auth_header, route_db_session, ks_admin_email
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email)
    )

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


def test_saving_the_same_settings_in_another_order_with_no_fee_records_nothing(
    client, auth_header, route_db_session, ks_admin_email
):
    # Each address is stored once and in no order, and an empty fee keeps the fee in force, so
    # this form asks for exactly what is stored.
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))
    reordered = _KS_SETTINGS_FORM | {
        'privilege_fee_cents': None,
        'privileges_emails': ['second@ks.example', 'PRIVILEGES@ks.example', 'second@ks.example'],
    }

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=reordered, headers=auth_header(ks_admin_email)
    )

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


# Nebraska's standing in a new database, where no state is a member yet.
_NE_STATUS_BEFORE_IT_IS_A_MEMBER = {
    'code': 'NE',
    'name': 'Nebraska',
    'is_member': False,
    'member_effective_on': None,
    'is_live': False,
    'can_be_sql': False,
    'can_be_sql_note': None,
}

_NO_ACCESS_TO_OK = {'code': 'FORBIDDEN', 'details': ['You have no access to OK']}


def test_reading_another_state_s_settings_returns_403(client, auth_header, ks_admin_email):
    response = client.get('/api/states/OK/settings', headers=auth_header(ks_admin_email))

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK)


def test_saving_another_state_s_settings_returns_403(client, auth_header, ks_admin_email):
    response = client.put(
        '/api/states/OK/settings', json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email)
    )

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK)


def test_state_staff_without_the_admin_permission_saving_settings_returns_403(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    staff = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_staff', state_code='KS', permissions={'KS': ['write']}
        ),
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(staff.email)
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the admin permission']},
    )


def test_settings_for_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session
):
    admin = run_on_app_event_loop(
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
    admin = run_on_app_event_loop(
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
def test_a_form_with_a_field_left_out_returns_422_and_keeps_the_contacts(
    client, auth_header, route_db_session, ks_admin_email, left_out
):
    # A field left out is refused rather than read as "remove this", which would retire contacts.
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    before = _fetch_contact_rows(client, route_db_session)
    form = {name: value for name, value in _KS_SETTINGS_FORM.items() if name != left_out}

    response = client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=headers)

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [f'body.{left_out}: Field required']},
    )
    assert _fetch_contact_rows(client, route_db_session) == before


@pytest.mark.parametrize(
    ('change', 'problem'),
    [
        (
            {'practice_requirements_url': 'http://ks.example/pa-practice'},
            "body.practice_requirements_url: String should match pattern '^https://\\S+$'",
        ),
        (
            {'applications_emails': ['not-an-address']},
            'body.applications_emails.0: String should match pattern '
            "'^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'",
        ),
        (
            {'privilege_fee_cents': -1},
            'body.privilege_fee_cents: Input should be greater than or equal to 0',
        ),
        (
            {'jurisprudence_requirement': 'exam'},
            "body.jurisprudence_requirement: Input should be 'none', 'attestation' or "
            "'proof_upload'",
        ),
        (
            {'administrator': {'name': '', 'email': 'kai@ks.example'}},
            'body.administrator.name: String should have at least 1 character',
        ),
        ({'unknown': 'field'}, 'body.unknown: Extra inputs are not permitted'),
    ],
    ids=[
        'link_that_is_not_https',
        'email_without_an_at_sign',
        'negative_fee',
        'unknown_kind_of_proof',
        'contact_without_a_name',
        'field_the_form_does_not_have',
    ],
)
def test_an_invalid_form_returns_422(client, auth_header, ks_admin_email, change, problem):
    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | change, headers=auth_header(ks_admin_email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [problem]},
    )


# Fees


def test_saving_a_new_fee_adds_a_fee_from_today_and_keeps_the_earlier_fee(
    client, auth_header, route_db_session, ks_admin_email
):
    async def _add_earlier_fee():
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

    run_on_app_event_loop(client, _add_earlier_fee)

    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))

    fees = _fetch_rows(
        client,
        route_db_session,
        select(Fee).where(col(Fee.state_code) == 'KS').order_by(col(Fee.effective_from)),
    )
    assert [(fee.amount_cents, fee.effective_from) for fee in fees] == [
        (5000, date(2026, 1, 1)),
        (10000, _fetch_compact_today(client, route_db_session)),
    ]


def test_a_second_fee_change_the_same_day_replaces_that_day_s_fee_and_adds_none(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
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


def test_saving_other_changes_with_the_fee_left_empty_keeps_the_fee(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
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


def test_saving_an_email_list_retires_an_address_left_out_of_it(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['privileges@ks.example']},
        headers=headers,
    )

    assert response.json()['data']['privileges_emails'] == ['privileges@ks.example']
    privileges = [c for c in _fetch_contact_rows(client, route_db_session) if c[0] == 'privileges']
    assert privileges == [
        ('privileges', 'privileges@ks.example', True),
        ('privileges', 'second@ks.example', False),
    ]


def test_adding_a_retired_address_again_brings_its_stored_contact_back_into_use(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    # This save leaves second@ks.example out, which retires it.
    client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['privileges@ks.example']},
        headers=headers,
    )

    # The address is given twice, in two cases, and is stored once.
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
    # The contact's history records that its retirement time was removed, once.
    history = _fetch_rows(client, route_db_session, select(StateContactHistory))
    brought_back = [row for row in history if row.removed is not None]
    assert [list(row.removed) for row in brought_back] == [['retired_at']]


def test_saving_an_address_stored_in_capitals_keeps_it_and_adds_no_second_contact(
    client, auth_header, route_db_session, ks_admin_email
):
    async def _add_contacts_stored_in_capitals():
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

    run_on_app_event_loop(client, _add_contacts_stored_in_capitals)

    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))

    contacts = _fetch_contact_rows(client, route_db_session)
    assert [c for c in contacts if c[0] in ('applications', 'administrator')] == [
        ('administrator', 'Kai@KS.example', True),
        ('applications', 'Licensing@KS.example', True),
    ]


def test_changing_the_contact_for_other_states_retires_the_old_contact(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    new_contact = {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'administrator': new_contact},
        headers=headers,
    )

    assert response.json()['data']['administrator'] == new_contact
    administrators = [
        c for c in _fetch_contact_rows(client, route_db_session) if c[0] == 'administrator'
    ]
    assert administrators == [
        ('administrator', 'kai@ks.example', False),
        ('administrator', 'kim@ks.example', True),
    ]


def test_changing_the_contact_back_to_a_retired_address_reuses_its_stored_contact(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    # This save replaces kai@ks.example, which retires it.
    client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM
        | {'administrator': {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}},
        headers=headers,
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


def test_saving_with_no_contact_for_other_states_retires_the_stored_contact(
    client, auth_header, route_db_session, ks_admin_email
):
    headers = auth_header(ks_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | {'administrator': None}, headers=headers
    )

    assert response.json()['data']['administrator'] is None
    assert ('administrator', 'kai@ks.example', False) in _fetch_contact_rows(
        client, route_db_session
    )


def test_saving_with_no_contact_when_none_is_stored_records_nothing(
    client, auth_header, route_db_session, ks_admin_email
):
    form = _KS_SETTINGS_FORM | {'administrator': None}
    client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=auth_header(ks_admin_email))

    client.put(_KS_SETTINGS_ENDPOINT, json=form, headers=auth_header(ks_admin_email))

    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


# The contacts directory


def test_state_staff_reading_the_contacts_directory_get_every_member_state_s_contact(
    client, auth_header, route_db_session, ks_admin_email
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))
    staff = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='OK')
    )

    response = client.get('/api/states/OK/member-contacts', headers=auth_header(staff.email))

    assert response.status_code == 200
    assert response.json()['data'] == [
        {
            'state_code': 'KS',
            'state_name': 'Kansas',
            'contact': {'name': 'Kai Kansas', 'email': 'kai@ks.example', 'phone': '555-0100'},
        },
        {'state_code': 'OK', 'state_name': 'Oklahoma', 'contact': None},
    ]


def test_commission_staff_reading_the_contacts_directory_get_every_member_state_s_contact(
    client, auth_header, ks_admin_email, commission_admin_email
):
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_admin_email))

    response = client.get(
        '/api/commission/member-contacts', headers=auth_header(commission_admin_email)
    )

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
    staff = run_on_app_event_loop(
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
    staff = run_on_app_event_loop(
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
    practitioner = run_on_app_event_loop(client, lambda: make_practitioner(route_db_session))
    user = run_on_app_event_loop(client, lambda: route_db_session.get(User, practitioner.user_id))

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


def test_the_commission_fee_is_zero_before_the_commission_sets_one(
    client, auth_header, commission_admin_email
):
    response = client.get('/api/commission/settings', headers=auth_header(commission_admin_email))

    assert response.json()['data']['compact_fee_cents'] == 0


def test_the_commission_settings_list_every_state_and_territory_with_its_standing(
    client, auth_header, ks_and_ok_live_members, commission_admin_email
):
    response = client.get('/api/commission/settings', headers=auth_header(commission_admin_email))

    states_by_code = {state['code']: state for state in response.json()['data']['states']}
    # The 50 states, the District of Columbia, and the five territories.
    assert len(states_by_code) == 56
    assert states_by_code['KS'] == _KS_STATUS
    assert states_by_code['NE'] == _NE_STATUS_BEFORE_IT_IS_A_MEMBER


def test_the_commission_saves_its_fee_once_per_change(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)

    first = client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)
    client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)

    assert first.json()['data']['compact_fee_cents'] == 1000
    assert _fetch_event_types(client, route_db_session, EventType.COMPACT_FEE_SET) == [
        'compact.fee_set'
    ]
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None)))
    assert [(fee.fee_type, fee.amount_cents) for fee in fees] == [('privilege', 1000)]


def test_the_commission_saving_a_membership_date_makes_the_state_a_member(
    client, auth_header, route_db_session, commission_admin_email
):
    form = _COMMISSION_FORM | {'member_effective_on': '2026-03-01', 'can_be_sql': True}

    response = client.put(
        '/api/commission/states/NE', json=form, headers=auth_header(commission_admin_email)
    )

    assert response.status_code == 200
    assert response.json()['data']['status'] == _NE_STATUS_BEFORE_IT_IS_A_MEMBER | {
        'is_member': True,
        'member_effective_on': '2026-03-01',
        'can_be_sql': True,
    }
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


def test_the_commission_makes_a_member_state_live(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    form = _COMMISSION_FORM | {'member_effective_on': '2026-03-01', 'can_be_sql': True}
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    live_status = _NE_STATUS_BEFORE_IT_IS_A_MEMBER | {
        'is_member': True,
        'member_effective_on': '2026-03-01',
        'is_live': True,
        'can_be_sql': True,
    }
    assert response.status_code == 200
    assert response.json()['data']['status'] == live_status
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == [
        'state.went_live'
    ]
    read = client.get('/api/commission/states/NE', headers=headers)
    assert read.json()['data']['status'] == live_status


def test_making_a_live_state_live_again_returns_409(
    client, auth_header, route_db_session, ks_and_ok_live_members, commission_admin_email
):
    response = client.post(
        '/api/commission/states/KS/go-live', headers=auth_header(commission_admin_email)
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'INVALID_TRANSITION', 'details': ['Kansas is already live']},
    )
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_the_commission_saving_the_same_form_again_records_nothing(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    form = _COMMISSION_FORM | {'member_effective_on': '2026-03-01', 'can_be_sql_note': 'x'}
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.put('/api/commission/states/NE', json=form, headers=headers)

    assert response.status_code == 200
    assert _fetch_event_types(client, route_db_session, EventType.STATE_CONFIGURED) == [
        'state.configured'
    ]


def test_the_commission_adds_a_member_before_the_state_sets_its_fee(
    client, auth_header, route_db_session, commission_admin_email
):
    form = _COMMISSION_FORM | {'privilege_fee_cents': None, 'member_effective_on': '2026-03-01'}

    response = client.put(
        '/api/commission/states/NE', json=form, headers=auth_header(commission_admin_email)
    )

    assert response.json()['data']['privilege_fee_cents'] is None
    assert (
        _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code) == 'NE')) == []
    )


def test_making_a_state_that_is_not_a_member_live_returns_409(
    client, auth_header, commission_admin_email
):
    response = client.post(
        '/api/commission/states/NE/go-live', headers=auth_header(commission_admin_email)
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska must be a member before it goes live'],
        },
    )


@pytest.mark.parametrize(
    ('membership', 'message'),
    [
        ({'member_effective_on': None}, 'Kansas is live, so it stays a member'),
        (
            {'member_effective_on': '2026-01-01', 'can_be_sql': False},
            'Kansas is live, so it stays a state of qualifying license',
        ),
    ],
    ids=['no_membership_date', 'cannot_be_a_state_of_qualifying_license'],
)
def test_saving_a_live_state_with_a_standing_a_live_state_cannot_have_returns_409(
    client, auth_header, ks_and_ok_live_members, commission_admin_email, membership, message
):
    response = client.put(
        '/api/commission/states/KS',
        json=_COMMISSION_FORM | membership,
        headers=auth_header(commission_admin_email),
    )

    assert response.status_code == 409
    assert response.json() == {'code': 'INVALID_TRANSITION', 'details': [message]}


def test_saving_that_a_state_can_be_a_state_of_qualifying_license_clears_the_note_on_why_not(
    client, auth_header, ks_and_ok_live_members, commission_admin_email
):
    headers = auth_header(commission_admin_email)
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


def test_the_commission_reading_an_unknown_state_code_returns_404(
    client, auth_header, commission_admin_email
):
    response = client.get('/api/commission/states/ZZ', headers=auth_header(commission_admin_email))

    assert response.status_code == 404
    assert response.json() == {'code': 'NOT_FOUND', 'details': ['No such state: ZZ']}


@pytest.mark.parametrize('left_out', ['member_effective_on', 'can_be_sql', 'can_be_sql_note'])
def test_a_commission_form_with_a_standing_field_left_out_returns_422_and_keeps_the_standing(
    client, auth_header, ks_and_ok_live_members, commission_admin_email, left_out
):
    live_member = _COMMISSION_FORM | {
        'member_effective_on': '2026-01-01',
        'can_be_sql': True,
    }
    form = {name: value for name, value in live_member.items() if name != left_out}

    response = client.put(
        '/api/commission/states/KS', json=form, headers=auth_header(commission_admin_email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [f'body.{left_out}: Field required']},
    )
    read = client.get('/api/commission/states/KS', headers=auth_header(commission_admin_email))
    assert read.json()['data']['status'] == _KS_STATUS


def test_making_a_state_live_before_its_membership_starts_returns_409(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    form = _COMMISSION_FORM | {'member_effective_on': '2099-01-01'}
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska cannot go live before its membership starts'],
        },
    )
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_making_a_state_that_cannot_be_a_state_of_qualifying_license_live_returns_409(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    form = _COMMISSION_FORM | {
        'member_effective_on': '2026-03-01',
        'can_be_sql': False,
        'can_be_sql_note': 'Background check not in place',
    }
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': [
                'Nebraska must be able to be a state of qualifying license before it goes live'
            ],
        },
    )
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_making_a_state_with_no_privilege_fee_live_returns_409(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    form = _COMMISSION_FORM | {
        'privilege_fee_cents': None,
        'member_effective_on': '2026-03-01',
        'can_be_sql': True,
    }
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska needs a privilege fee before it goes live'],
        },
    )
    assert _fetch_event_types(client, route_db_session, EventType.STATE_WENT_LIVE) == []


def test_the_commission_saving_no_membership_date_for_a_member_that_is_not_live_removes_it(
    client, auth_header, route_db_session, commission_admin_email
):
    headers = auth_header(commission_admin_email)
    client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_FORM | {'member_effective_on': '2026-03-01'},
        headers=headers,
    )

    response = client.put('/api/commission/states/NE', json=_COMMISSION_FORM, headers=headers)

    assert response.status_code == 200
    assert response.json()['data']['status'] == _NE_STATUS_BEFORE_IT_IS_A_MEMBER


def test_saving_a_commission_fee_of_zero_when_none_is_set_records_nothing(
    client, auth_header, route_db_session, commission_admin_email
):
    response = client.put(
        '/api/commission/fee', json={'amount_cents': 0}, headers=auth_header(commission_admin_email)
    )

    assert response.json()['data']['compact_fee_cents'] == 0
    assert _fetch_event_types(client, route_db_session, EventType.COMPACT_FEE_SET) == []
    fees = _fetch_rows(client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None)))
    assert fees == []


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('GET', '/api/commission/settings', None),
        ('PUT', '/api/commission/fee', {'amount_cents': 0}),
    ],
    ids=['reading_the_settings', 'saving_the_fee'],
)
def test_a_state_administrator_using_the_commission_s_settings_returns_403(
    client, auth_header, ks_admin_email, method, path, body
):
    response = client.request(method, path, json=body, headers=auth_header(ks_admin_email))

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the compact_admin permission']},
    )
