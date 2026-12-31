"""A state's settings, which its administrator saves, and the contacts directory that state staff
and the Commission read."""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from licensing_api.config import UserPool
from licensing_api.days import get_compact_today
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.fee import Fee
from licensing_api.repo.history import FeeHistory, StateContactHistory, StateHistory
from licensing_api.repo.state import State
from licensing_api.repo.state_contact import ContactPurpose, StateContact
from licensing_api.repo.user import User
from tests.conftest import AuthHeaderBuilder
from tests.factories import (
    get_system_user_id,
    make_practitioner,
    make_privilege_fee,
    make_state_contact,
    make_user,
)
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
# The form the Commission saves for one state: the state's own settings, and the three fields
# only the Commission may set. Here they describe a state that is not a member.
_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER = _KS_SETTINGS_FORM | {
    'member_effective_on': None,
    'can_be_qualifying_license_state': False,
    'can_be_qualifying_license_state_note': None,
}
# The membership status the Commission's routes return for Kansas once the
# ks_and_ok_live_members fixture (tests/conftest.py) has run. Only the Commission changes it.
_KS_MEMBERSHIP_STATUS = {
    'code': 'KS',
    'name': 'Kansas',
    'is_member': True,
    'member_effective_on': '2026-01-01',
    'is_live': True,
    'can_be_qualifying_license_state': True,
    'can_be_qualifying_license_state_note': None,
}
# The membership status of Nebraska once the ne_is_not_a_member fixture has run.
_NE_NOT_A_MEMBER_STATUS = {
    'code': 'NE',
    'name': 'Nebraska',
    'is_member': False,
    'member_effective_on': None,
    'is_live': False,
    'can_be_qualifying_license_state': False,
    'can_be_qualifying_license_state_note': None,
}
_NO_ACCESS_TO_OK_RESPONSE_BODY = {'code': 'FORBIDDEN', 'details': ['You have no access to OK']}
_COMPACT_ADMIN_NEEDED_RESPONSE_BODY = {
    'code': 'FORBIDDEN',
    'details': ['You need the compact_admin permission'],
}
_NO_SUCH_MEMBER_STATE_NE_RESPONSE_BODY = {
    'code': 'NOT_FOUND',
    'details': ['No such member state: NE'],
}
# What both contacts directories return once Kansas has saved _KS_SETTINGS_FORM: Oklahoma is a
# member and has saved no contact.
_KS_AND_OK_MEMBER_CONTACTS = [
    {
        'state_code': 'KS',
        'state_name': 'Kansas',
        'contact': {'name': 'Kai Kansas', 'email': 'kai@ks.example', 'phone': '555-0100'},
    },
    {'state_code': 'OK', 'state_name': 'Oklahoma', 'contact': None},
]


@pytest.fixture
def ne_is_not_a_member(client: TestClient, route_db_session: AsyncSession) -> None:
    """Make Nebraska a state that is not a member, whatever the database held for it."""
    set_state_columns(
        client,
        route_db_session,
        ['NE'],
        is_member=False,
        member_effective_on=None,
        is_live=False,
        can_be_qualifying_license_state=False,
        can_be_qualifying_license_state_note=None,
    )


@pytest.fixture
def ks_state_admin_email(
    client: TestClient, route_db_session: AsyncSession, ks_and_ok_live_members: None
) -> str:
    """Insert a Kansas state administrator, with Kansas a live member, and return their email."""
    ks_state_admin = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'KS': ['admin']}
        ),
    )
    return ks_state_admin.email


@pytest.fixture
def compact_admin_email(client: TestClient, route_db_session: AsyncSession) -> str:
    """Insert a Commission staff member and return their email."""
    return run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='compact_admin')
    ).email


def _fetch_types_of_recorded_events_among(
    client: TestClient, session: AsyncSession, *event_types: EventType
) -> list[str]:
    """Return the type of every recorded event that is one of ``event_types``, whatever record it is about, oldest first."""

    async def _fetch_types_of_events_of_the_given_types() -> list[str]:
        statement = (
            select(DomainEvent.type)
            .where(col(DomainEvent.type).in_(event_types))
            .order_by(col(DomainEvent.id))
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _fetch_types_of_events_of_the_given_types)


def _fetch_all_rows_for_statement[RowModel](
    client: TestClient, session: AsyncSession, statement: SelectOfScalar[RowModel]
) -> list[RowModel]:
    """Return every row ``statement`` selects, read from the database and not from objects the session already holds."""

    async def _fetch_rows_ignoring_cached_objects() -> list[RowModel]:
        session.expunge_all()
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _fetch_rows_ignoring_cached_objects)


def _fetch_contact_purpose_email_and_is_current(
    client: TestClient, session: AsyncSession, state_code: str
) -> list[tuple[str, str, bool]]:
    """Return ``(purpose, email, is still in use)`` for every contact row of the state, in that order."""
    state_contacts = _fetch_all_rows_for_statement(
        client,
        session,
        select(StateContact)
        .where(col(StateContact.state_code) == state_code)
        .order_by(col(StateContact.purpose), col(StateContact.email)),
    )
    return [
        (state_contact.purpose, state_contact.email, state_contact.retired_at is None)
        for state_contact in state_contacts
    ]


def _fetch_ks_contacts_with_purpose(
    client: TestClient, session: AsyncSession, *purposes: str
) -> list[tuple[str, str, bool]]:
    """Return ``(purpose, email, is still in use)`` for the Kansas contact rows with one of ``purposes``."""
    return [
        contact
        for contact in _fetch_contact_purpose_email_and_is_current(client, session, 'KS')
        if contact[0] in purposes
    ]


def _fetch_status_of_every_state(client: TestClient, session: AsyncSession) -> list[dict[str, Any]]:
    """Return the membership status of every state in the database, as the Commission's settings list it: by state name."""
    all_states = _fetch_all_rows_for_statement(
        client, session, select(State).order_by(col(State.name))
    )
    return [
        {
            'code': state.code,
            'name': state.name,
            'is_member': state.is_member,
            'member_effective_on': (
                state.member_effective_on and state.member_effective_on.isoformat()
            ),
            'is_live': state.is_live,
            'can_be_qualifying_license_state': state.can_be_qualifying_license_state,
            'can_be_qualifying_license_state_note': state.can_be_qualifying_license_state_note,
        }
        for state in all_states
    ]


# A state's administrator


def test_saved_settings_are_returned_by_the_save_and_by_a_later_read(
    client, auth_header, ks_state_admin_email
):
    saved_settings = {'status': _KS_MEMBERSHIP_STATUS, **_KS_SETTINGS_FORM}

    save_response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )
    read_response = client.get(_KS_SETTINGS_ENDPOINT, headers=auth_header(ks_state_admin_email))

    assert (save_response.status_code, save_response.json()) == (200, {'data': saved_settings})
    assert (read_response.status_code, read_response.json()) == (200, {'data': saved_settings})


def test_saving_settings_records_one_event_and_the_changed_columns(
    client, auth_header, route_db_session, ks_state_admin_email
):
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED
    ) == ['state.configured']
    ks_history = _fetch_all_rows_for_statement(
        client, route_db_session, select(StateHistory).where(col(StateHistory.state_code) == 'KS')
    )
    # A state starts with every requirement 'none' and no link, so these three are the only
    # columns of the states table the form changes. The fee and the emails are other tables.
    assert ks_history[-1].updated == {
        'jurisprudence_requirement': 'attestation',
        'prescriptive_authority_requirement': 'proof_upload',
        'practice_requirements_url': 'https://ks.example/pa-practice',
    }


def test_saving_the_same_settings_again_records_no_second_event(
    client, auth_header, route_db_session, ks_state_admin_email
):
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    assert response.status_code == 200
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED
    ) == ['state.configured']


def test_saving_the_stored_addresses_reordered_repeated_and_in_capitals_with_no_fee_records_no_second_event(
    client, auth_header, route_db_session, ks_state_admin_email
):
    # Each address is stored once, in lower case and in no order, and an empty fee keeps the fee
    # in force, so this form asks for exactly what is stored.
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )
    form_equal_to_what_is_stored = _KS_SETTINGS_FORM | {
        'privilege_fee_cents': None,
        'privileges_emails': ['second@ks.example', 'PRIVILEGES@ks.example', 'second@ks.example'],
    }

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=form_equal_to_what_is_stored,
        headers=auth_header(ks_state_admin_email),
    )

    assert response.status_code == 200
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED
    ) == ['state.configured']


def test_reading_another_states_settings_returns_403(client, auth_header, ks_state_admin_email):
    response = client.get('/api/states/OK/settings', headers=auth_header(ks_state_admin_email))

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK_RESPONSE_BODY)


def test_saving_another_states_settings_returns_403(client, auth_header, ks_state_admin_email):
    response = client.put(
        '/api/states/OK/settings',
        json=_KS_SETTINGS_FORM,
        headers=auth_header(ks_state_admin_email),
    )

    assert (response.status_code, response.json()) == (403, _NO_ACCESS_TO_OK_RESPONSE_BODY)


def test_state_staff_without_the_admin_grant_saving_settings_returns_403(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    ks_staff_with_write_grant = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_staff', state_code='KS', permissions={'KS': ['write']}
        ),
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM,
        headers=auth_header(ks_staff_with_write_grant.email),
    )

    assert (response.status_code, response.json()) == (
        403,
        {'code': 'FORBIDDEN', 'details': ['You need the admin permission']},
    )


def test_reading_settings_for_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session, ne_is_not_a_member
):
    ne_state_admin = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='NE', permissions={'NE': ['admin']}
        ),
    )

    response = client.get('/api/states/NE/settings', headers=auth_header(ne_state_admin.email))

    assert (response.status_code, response.json()) == (404, _NO_SUCH_MEMBER_STATE_NE_RESPONSE_BODY)


def test_reading_settings_for_an_unknown_state_code_returns_404(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    # ZZ is no state's code. The grant names it so that the refusal is the missing state and not
    # a missing grant.
    state_admin_with_a_grant_in_zz = run_on_app_event_loop(
        client,
        lambda: make_user(
            route_db_session, role='state_admin', state_code='KS', permissions={'ZZ': ['admin']}
        ),
    )

    response = client.get(
        '/api/states/ZZ/settings', headers=auth_header(state_admin_with_a_grant_in_zz.email)
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such member state: ZZ']},
    )


@pytest.mark.parametrize('missing_field', ['administrator', 'applications_emails'])
def test_a_form_missing_a_field_returns_422_and_keeps_the_contacts(
    client, auth_header, route_db_session, ks_state_admin_email, missing_field
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    contacts_before = _fetch_contact_purpose_email_and_is_current(client, route_db_session, 'KS')
    form_missing_the_field = {
        name: value for name, value in _KS_SETTINGS_FORM.items() if name != missing_field
    }

    response = client.put(_KS_SETTINGS_ENDPOINT, json=form_missing_the_field, headers=headers)

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [f'body.{missing_field}: Field required']},
    )
    assert (
        _fetch_contact_purpose_email_and_is_current(client, route_db_session, 'KS')
        == contacts_before
    )


@pytest.mark.parametrize(
    ('invalid_change', 'message'),
    [
        (
            {'practice_requirements_url': 'http://ks.example/pa-practice'},
            "body.practice_requirements_url: String should match pattern '^https://\\S+$'",
        ),
        (
            {'applications_emails': ['not-an-address']},
            "body.applications_emails.0: String should match pattern '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'",
        ),
        (
            {'privilege_fee_cents': -1},
            'body.privilege_fee_cents: Input should be greater than or equal to 0',
        ),
        (
            {'jurisprudence_requirement': 'exam'},
            "body.jurisprudence_requirement: Input should be 'none', 'attestation' or 'proof_upload'",
        ),
        (
            {'administrator': {'name': '', 'email': 'kai@ks.example'}},
            'body.administrator.name: String should have at least 1 character',
        ),
        ({'unknown': 'field'}, 'body.unknown: Extra inputs are not permitted'),
    ],
    ids=[
        'practice_requirements_link_that_is_not_https',
        'applications_email_that_is_not_an_address',
        'negative_fee',
        'unknown_jurisprudence_requirement',
        'administrator_with_a_blank_name',
        'unknown_field',
    ],
)
def test_an_invalid_form_returns_422(
    client, auth_header, ks_state_admin_email, invalid_change, message
):
    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | invalid_change,
        headers=auth_header(ks_state_admin_email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [message]},
    )


# Fees


def test_saving_a_new_fee_adds_a_row_from_today_and_keeps_the_earlier_fee(
    client, auth_header, route_db_session, ks_state_admin_email
):
    run_on_app_event_loop(
        client,
        lambda: make_privilege_fee(
            route_db_session, 'KS', amount_cents=5000, effective_from=date(2026, 1, 1)
        ),
    )
    today = run_on_app_event_loop(client, lambda: get_compact_today(route_db_session))

    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    ks_fees = _fetch_all_rows_for_statement(
        client,
        route_db_session,
        select(Fee).where(col(Fee.state_code) == 'KS').order_by(col(Fee.effective_from)),
    )
    assert [(fee.amount_cents, fee.effective_from) for fee in ks_fees] == [
        (5000, date(2026, 1, 1)),
        (10000, today),
    ]


def test_a_second_fee_change_the_same_day_updates_that_days_row(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privilege_fee_cents': 12500},
        headers=headers,
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'privilege_fee_cents': 12500,
        }
    }
    ks_fees = _fetch_all_rows_for_statement(
        client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS')
    )
    assert [fee.amount_cents for fee in ks_fees] == [12500]
    fee_history = _fetch_all_rows_for_statement(
        client,
        route_db_session,
        select(FeeHistory).where(col(FeeHistory.entity_id) == ks_fees[0].id),
    )
    # The first history row holds every column of the new fee row, its timestamps included, so
    # only the amount is compared.
    assert [(history_row.updated or {})['amount_cents'] for history_row in fee_history] == [
        10000,
        12500,
    ]


def test_saving_other_changes_without_a_fee_leaves_the_fee_as_it_is(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    # The discipline list changes too, so the save runs rather than finding nothing to change.
    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM
        | {'privilege_fee_cents': None, 'discipline_emails': ['enforcement@ks.example']},
        headers=headers,
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'discipline_emails': ['enforcement@ks.example'],
        }
    }
    ks_fees = _fetch_all_rows_for_statement(
        client, route_db_session, select(Fee).where(col(Fee.state_code) == 'KS')
    )
    assert [fee.amount_cents for fee in ks_fees] == [10000]


# Email lists, and the contact for other states: the one person a state names for other member
# states and the Commission to reach. An address or contact that is removed keeps its row, which
# is marked as no longer in use.


def test_saving_an_email_list_without_a_stored_address_marks_that_address_as_no_longer_in_use(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['privileges@ks.example']},
        headers=headers,
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'privileges_emails': ['privileges@ks.example'],
        }
    }
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'privileges') == [
        ('privileges', 'privileges@ks.example', True),
        ('privileges', 'second@ks.example', False),
    ]


def test_saving_an_email_list_with_an_address_removed_earlier_puts_its_row_back_in_use(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['privileges@ks.example']},
        headers=headers,
    )

    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    # Two rows and not three: the row for second@ks.example is the one first stored.
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'privileges') == [
        ('privileges', 'privileges@ks.example', True),
        ('privileges', 'second@ks.example', True),
    ]
    contact_history = _fetch_all_rows_for_statement(
        client, route_db_session, select(StateContactHistory)
    )
    # A history row that removed ``retired_at`` is a contact row put back in use.
    assert [
        list(history_row.removed)
        for history_row in contact_history
        if history_row.removed is not None
    ] == [['retired_at']]


def test_saving_one_address_twice_in_different_capitals_stores_it_once_in_lower_case(
    client, auth_header, route_db_session, ks_state_admin_email
):
    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'privileges_emails': ['SECOND@ks.example', 'second@ks.example']},
        headers=auth_header(ks_state_admin_email),
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'privileges_emails': ['second@ks.example'],
        }
    }
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'privileges') == [
        ('privileges', 'second@ks.example', True)
    ]


def test_a_stored_address_in_capitals_is_kept_rather_than_added_again(
    client, auth_header, route_db_session, ks_state_admin_email
):
    async def _insert_ks_contacts_with_capitals_in_their_emails() -> None:
        await make_state_contact(
            route_db_session, 'KS', ContactPurpose.APPLICATIONS, 'Licensing@KS.example'
        )
        route_db_session.add(
            StateContact(
                state_code='KS',
                purpose=ContactPurpose.ADMINISTRATOR,
                email='Kai@KS.example',
                name='Kai Kansas',
                created_by=await get_system_user_id(route_db_session),
            )
        )
        await route_db_session.flush()

    run_on_app_event_loop(client, _insert_ks_contacts_with_capitals_in_their_emails)

    # The form holds the same two addresses in lower case.
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    assert _fetch_ks_contacts_with_purpose(
        client, route_db_session, 'applications', 'administrator'
    ) == [
        ('administrator', 'Kai@KS.example', True),
        ('applications', 'Licensing@KS.example', True),
    ]


def test_saving_a_new_contact_for_other_states_marks_the_old_one_as_no_longer_in_use(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    new_administrator = {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'administrator': new_administrator},
        headers=headers,
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'administrator': new_administrator,
        }
    }
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'administrator') == [
        ('administrator', 'kai@ks.example', False),
        ('administrator', 'kim@ks.example', True),
    ]


def test_saving_an_earlier_contact_for_other_states_again_puts_its_row_back_in_use_with_the_new_name(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)
    new_administrator = {'name': 'Kim Kansas', 'email': 'kim@ks.example', 'phone': None}
    client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'administrator': new_administrator},
        headers=headers,
    )

    response = client.put(
        _KS_SETTINGS_ENDPOINT,
        json=_KS_SETTINGS_FORM | {'administrator': {'name': 'Kai K.', 'email': 'kai@ks.example'}},
        headers=headers,
    )

    assert response.json() == {
        'data': {
            'status': _KS_MEMBERSHIP_STATUS,
            **_KS_SETTINGS_FORM,
            'administrator': {'name': 'Kai K.', 'email': 'kai@ks.example', 'phone': None},
        }
    }
    # Two rows and not three: the row for kai@ks.example is the one first stored.
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'administrator') == [
        ('administrator', 'kai@ks.example', True),
        ('administrator', 'kim@ks.example', False),
    ]


def test_saving_no_contact_for_other_states_marks_the_stored_one_as_no_longer_in_use(
    client, auth_header, route_db_session, ks_state_admin_email
):
    headers = auth_header(ks_state_admin_email)
    client.put(_KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=headers)

    response = client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM | {'administrator': None}, headers=headers
    )

    assert response.json() == {
        'data': {'status': _KS_MEMBERSHIP_STATUS, **_KS_SETTINGS_FORM, 'administrator': None}
    }
    assert _fetch_ks_contacts_with_purpose(client, route_db_session, 'administrator') == [
        ('administrator', 'kai@ks.example', False)
    ]


def test_saving_no_contact_for_other_states_when_none_is_stored_records_no_second_event(
    client, auth_header, route_db_session, ks_state_admin_email
):
    form_with_no_contact = _KS_SETTINGS_FORM | {'administrator': None}
    client.put(
        _KS_SETTINGS_ENDPOINT, json=form_with_no_contact, headers=auth_header(ks_state_admin_email)
    )

    client.put(
        _KS_SETTINGS_ENDPOINT, json=form_with_no_contact, headers=auth_header(ks_state_admin_email)
    )

    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED
    ) == ['state.configured']


# The contacts directory


def test_state_staff_reading_the_contacts_directory_get_every_member_states_contact(
    client, auth_header, route_db_session, ks_state_admin_email
):
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )
    ok_state_staff = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='OK')
    )

    response = client.get(
        '/api/states/OK/member-contacts', headers=auth_header(ok_state_staff.email)
    )

    assert (response.status_code, response.json()) == (200, {'data': _KS_AND_OK_MEMBER_CONTACTS})


def test_a_commission_staff_member_reading_the_contacts_directory_gets_every_member_states_contact(
    client, auth_header, ks_state_admin_email, compact_admin_email
):
    client.put(
        _KS_SETTINGS_ENDPOINT, json=_KS_SETTINGS_FORM, headers=auth_header(ks_state_admin_email)
    )

    response = client.get(
        '/api/commission/member-contacts', headers=auth_header(compact_admin_email)
    )

    assert (response.status_code, response.json()) == (200, {'data': _KS_AND_OK_MEMBER_CONTACTS})


def test_state_staff_reading_the_commissions_contacts_directory_returns_403(
    client, auth_header, route_db_session, ks_and_ok_live_members
):
    ks_state_staff = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='KS')
    )

    response = client.get(
        '/api/commission/member-contacts', headers=auth_header(ks_state_staff.email)
    )

    assert (response.status_code, response.json()) == (403, _COMPACT_ADMIN_NEEDED_RESPONSE_BODY)


def test_the_contacts_directory_for_staff_in_a_state_that_is_not_a_member_returns_404(
    client, auth_header, route_db_session, ks_and_ok_live_members, ne_is_not_a_member
):
    ne_state_staff = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='state_staff', state_code='NE')
    )

    response = client.get(
        '/api/states/NE/member-contacts', headers=auth_header(ne_state_staff.email)
    )

    assert (response.status_code, response.json()) == (404, _NO_SUCH_MEMBER_STATE_NE_RESPONSE_BODY)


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
    pa = run_on_app_event_loop(client, lambda: route_db_session.get(User, practitioner.user_id))

    response = client.get(path, headers=auth_header(pa.email, UserPool.PA))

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


def test_the_commissions_settings_show_a_zero_fee_and_every_state_before_anything_is_saved(
    client, auth_header, route_db_session, compact_admin_email
):
    # No test inserts a Commission fee, and with no fee row the Commission's fee is 0. The states
    # are the rows the migrations insert.
    status_of_every_state = _fetch_status_of_every_state(client, route_db_session)

    response = client.get('/api/commission/settings', headers=auth_header(compact_admin_email))

    assert (response.status_code, response.json()) == (
        200,
        {'data': {'compact_fee_cents': 0, 'states': status_of_every_state}},
    )


def test_saving_the_same_commission_fee_twice_records_one_event_and_one_fee_row(
    client, auth_header, route_db_session, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    status_of_every_state = _fetch_status_of_every_state(client, route_db_session)

    first_response = client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)
    client.put('/api/commission/fee', json={'amount_cents': 1000}, headers=headers)

    assert first_response.json() == {
        'data': {'compact_fee_cents': 1000, 'states': status_of_every_state}
    }
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.COMPACT_FEE_SET
    ) == ['compact.fee_set']
    # A fee row with no state code is the Commission's.
    commission_fees = _fetch_all_rows_for_statement(
        client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None))
    )
    assert [(fee.fee_type, fee.amount_cents) for fee in commission_fees] == [('privilege', 1000)]


def test_saving_the_commission_fee_already_in_force_by_default_records_nothing(
    client, auth_header, route_db_session, compact_admin_email
):
    status_of_every_state = _fetch_status_of_every_state(client, route_db_session)

    # With no fee row the Commission's fee is 0, so saving 0 changes nothing.
    response = client.put(
        '/api/commission/fee', json={'amount_cents': 0}, headers=auth_header(compact_admin_email)
    )

    assert response.json() == {'data': {'compact_fee_cents': 0, 'states': status_of_every_state}}
    assert (
        _fetch_types_of_recorded_events_among(client, route_db_session, EventType.COMPACT_FEE_SET)
        == []
    )
    commission_fees = _fetch_all_rows_for_statement(
        client, route_db_session, select(Fee).where(col(Fee.state_code).is_(None))
    )
    assert commission_fees == []


def test_the_commission_saving_a_membership_start_date_makes_the_state_a_member(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    form_for_a_member = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2026-03-01',
        'can_be_qualifying_license_state': True,
    }

    response = client.put(
        '/api/commission/states/NE',
        json=form_for_a_member,
        headers=auth_header(compact_admin_email),
    )

    assert (response.status_code, response.json()) == (
        200,
        {
            'data': {
                'status': _NE_NOT_A_MEMBER_STATUS
                | {
                    'is_member': True,
                    'member_effective_on': '2026-03-01',
                    'can_be_qualifying_license_state': True,
                },
                **_KS_SETTINGS_FORM,
            }
        },
    )
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED, EventType.STATE_WENT_LIVE
    ) == ['state.configured']


@pytest.fixture
def ne_is_a_member_that_is_not_live(
    client: TestClient,
    route_db_session: AsyncSession,
    compact_admin_email: str,
    auth_header: AuthHeaderBuilder,
) -> None:
    """Have the Commission save Nebraska as a member from 1 March 2026 that can be a state of qualifying license, with a privilege fee."""
    client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER
        | {'member_effective_on': '2026-03-01', 'can_be_qualifying_license_state': True},
        headers=auth_header(compact_admin_email),
    )


_NE_LIVE_MEMBER_SETTINGS = {
    'status': _NE_NOT_A_MEMBER_STATUS
    | {
        'is_member': True,
        'member_effective_on': '2026-03-01',
        'is_live': True,
        'can_be_qualifying_license_state': True,
    },
    **_KS_SETTINGS_FORM,
}


def test_making_a_member_live_returns_it_as_live_to_this_and_later_reads_and_records_one_event(
    client,
    auth_header,
    route_db_session,
    ne_is_not_a_member,
    ne_is_a_member_that_is_not_live,
    compact_admin_email,
):
    headers = auth_header(compact_admin_email)

    go_live_response = client.post('/api/commission/states/NE/go-live', headers=headers)
    read_response = client.get('/api/commission/states/NE', headers=headers)

    assert (go_live_response.status_code, go_live_response.json()) == (
        200,
        {'data': _NE_LIVE_MEMBER_SETTINGS},
    )
    assert read_response.json() == {'data': _NE_LIVE_MEMBER_SETTINGS}
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_WENT_LIVE
    ) == ['state.went_live']


def test_making_a_live_state_live_again_returns_409(
    client,
    auth_header,
    route_db_session,
    ne_is_not_a_member,
    ne_is_a_member_that_is_not_live,
    compact_admin_email,
):
    headers = auth_header(compact_admin_email)
    client.post('/api/commission/states/NE/go-live', headers=headers)

    second_go_live = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (second_go_live.status_code, second_go_live.json()) == (
        409,
        {'code': 'INVALID_TRANSITION', 'details': ['Nebraska is already live']},
    )
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_WENT_LIVE
    ) == ['state.went_live']


def test_the_commission_saving_the_same_form_again_records_no_second_event(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    form = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2026-03-01',
        'can_be_qualifying_license_state_note': 'Background check not in place',
    }
    client.put('/api/commission/states/NE', json=form, headers=headers)

    response = client.put('/api/commission/states/NE', json=form, headers=headers)

    assert response.status_code == 200
    assert _fetch_types_of_recorded_events_among(
        client, route_db_session, EventType.STATE_CONFIGURED
    ) == ['state.configured']


def test_the_commission_saving_a_member_with_no_fee_stores_no_fee_row(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    # The Commission may add a member before the state has set its fee.
    form_with_no_fee = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'privilege_fee_cents': None,
        'member_effective_on': '2026-03-01',
    }

    response = client.put(
        '/api/commission/states/NE', json=form_with_no_fee, headers=auth_header(compact_admin_email)
    )

    assert (response.status_code, response.json()) == (
        200,
        {
            'data': {
                'status': _NE_NOT_A_MEMBER_STATUS
                | {'is_member': True, 'member_effective_on': '2026-03-01'},
                **_KS_SETTINGS_FORM,
                'privilege_fee_cents': None,
            }
        },
    )
    assert (
        _fetch_all_rows_for_statement(
            client, route_db_session, select(Fee).where(col(Fee.state_code) == 'NE')
        )
        == []
    )


def test_making_a_state_that_is_not_a_member_live_returns_409(
    client, auth_header, ne_is_not_a_member, compact_admin_email
):
    response = client.post(
        '/api/commission/states/NE/go-live', headers=auth_header(compact_admin_email)
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska must be a member before it goes live'],
        },
    )


def test_removing_membership_from_a_live_state_returns_409(
    client, auth_header, ks_and_ok_live_members, compact_admin_email
):
    response = client.put(
        '/api/commission/states/KS',
        json=_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {'member_effective_on': None},
        headers=auth_header(compact_admin_email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'INVALID_TRANSITION', 'details': ['Kansas is live, so it stays a member']},
    )


def test_saving_a_live_state_as_unable_to_be_a_state_of_qualifying_license_returns_409(
    client, auth_header, ks_and_ok_live_members, compact_admin_email
):
    response = client.put(
        '/api/commission/states/KS',
        json=_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER
        | {'member_effective_on': '2026-01-01', 'can_be_qualifying_license_state': False},
        headers=auth_header(compact_admin_email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Kansas is live, so it stays a state of qualifying license'],
        },
    )


def test_the_note_on_why_a_state_cannot_be_a_state_of_qualifying_license_is_cleared_once_it_can_be(
    client, auth_header, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    form_for_a_member = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2026-01-01'
    }
    ne_member_status = _NE_NOT_A_MEMBER_STATUS | {
        'is_member': True,
        'member_effective_on': '2026-01-01',
    }
    saved_as_unable_to_be_one = client.put(
        '/api/commission/states/NE',
        json=form_for_a_member
        | {
            'can_be_qualifying_license_state': False,
            'can_be_qualifying_license_state_note': 'Background check not in place',
        },
        headers=headers,
    )

    # The note sent with ``can_be_qualifying_license_state`` true is not stored: a state that can be one has no reason
    # to give.
    saved_as_able_to_be_one = client.put(
        '/api/commission/states/NE',
        json=form_for_a_member
        | {
            'can_be_qualifying_license_state': True,
            'can_be_qualifying_license_state_note': 'Background check now in place',
        },
        headers=headers,
    )

    assert saved_as_unable_to_be_one.json()['data']['status'] == ne_member_status | {
        'can_be_qualifying_license_state_note': 'Background check not in place'
    }
    assert saved_as_able_to_be_one.json()['data']['status'] == ne_member_status | {
        'can_be_qualifying_license_state': True
    }


def test_reading_the_commissions_settings_for_an_unknown_state_code_returns_404(
    client, auth_header, compact_admin_email
):
    response = client.get('/api/commission/states/ZZ', headers=auth_header(compact_admin_email))

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['No such state: ZZ']},
    )


@pytest.mark.parametrize(
    'missing_field',
    [
        'member_effective_on',
        'can_be_qualifying_license_state',
        'can_be_qualifying_license_state_note',
    ],
)
def test_a_commission_form_missing_a_membership_field_returns_422_and_changes_nothing(
    client, auth_header, ks_and_ok_live_members, compact_admin_email, missing_field
):
    form_for_a_live_member = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2026-01-01',
        'can_be_qualifying_license_state': True,
    }
    form_missing_the_field = {
        name: value for name, value in form_for_a_live_member.items() if name != missing_field
    }

    response = client.put(
        '/api/commission/states/KS',
        json=form_missing_the_field,
        headers=auth_header(compact_admin_email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [f'body.{missing_field}: Field required']},
    )
    read_response = client.get(
        '/api/commission/states/KS', headers=auth_header(compact_admin_email)
    )
    assert read_response.json()['data']['status'] == _KS_MEMBERSHIP_STATUS


def test_making_a_state_live_before_its_membership_starts_returns_409(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    # 2099 is later than any day these tests run.
    form_for_a_member_from_2099 = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2099-01-01'
    }
    client.put('/api/commission/states/NE', json=form_for_a_member_from_2099, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska cannot go live before its membership starts'],
        },
    )
    assert (
        _fetch_types_of_recorded_events_among(client, route_db_session, EventType.STATE_WENT_LIVE)
        == []
    )


def test_making_a_state_that_cannot_be_a_state_of_qualifying_license_live_returns_409(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    form_for_a_member_that_cannot_be_one = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'member_effective_on': '2026-03-01',
        'can_be_qualifying_license_state': False,
        'can_be_qualifying_license_state_note': 'Background check not in place',
    }
    client.put(
        '/api/commission/states/NE', json=form_for_a_member_that_cannot_be_one, headers=headers
    )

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
    assert (
        _fetch_types_of_recorded_events_among(client, route_db_session, EventType.STATE_WENT_LIVE)
        == []
    )


def test_making_a_state_with_no_privilege_fee_live_returns_409(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    form_for_a_member_with_no_fee = _COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {
        'privilege_fee_cents': None,
        'member_effective_on': '2026-03-01',
        'can_be_qualifying_license_state': True,
    }
    client.put('/api/commission/states/NE', json=form_for_a_member_with_no_fee, headers=headers)

    response = client.post('/api/commission/states/NE/go-live', headers=headers)

    assert (response.status_code, response.json()) == (
        409,
        {
            'code': 'INVALID_TRANSITION',
            'details': ['Nebraska needs a privilege fee before it goes live'],
        },
    )
    assert (
        _fetch_types_of_recorded_events_among(client, route_db_session, EventType.STATE_WENT_LIVE)
        == []
    )


def test_the_commission_saving_no_start_date_for_a_member_that_is_not_live_removes_its_membership(
    client, auth_header, route_db_session, ne_is_not_a_member, compact_admin_email
):
    headers = auth_header(compact_admin_email)
    client.put(
        '/api/commission/states/NE',
        json=_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER | {'member_effective_on': '2026-03-01'},
        headers=headers,
    )

    response = client.put(
        '/api/commission/states/NE', json=_COMMISSION_STATE_FORM_FOR_A_NON_MEMBER, headers=headers
    )

    assert (response.status_code, response.json()) == (
        200,
        {'data': {'status': _NE_NOT_A_MEMBER_STATUS, **_KS_SETTINGS_FORM}},
    )


def test_a_state_admin_reading_the_commissions_settings_returns_403(
    client, auth_header, ks_state_admin_email
):
    response = client.get('/api/commission/settings', headers=auth_header(ks_state_admin_email))

    assert (response.status_code, response.json()) == (403, _COMPACT_ADMIN_NEEDED_RESPONSE_BODY)


def test_a_state_admin_saving_the_commission_fee_returns_403(
    client, auth_header, route_db_session, ks_state_admin_email
):
    response = client.put(
        '/api/commission/fee', json={'amount_cents': 0}, headers=auth_header(ks_state_admin_email)
    )

    assert (response.status_code, response.json()) == (403, _COMPACT_ADMIN_NEEDED_RESPONSE_BODY)
