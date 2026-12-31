"""The PA's own profile: what the application's first step reads and saves."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.repo.domain_event import EventType
from licensing_api.repo.history import PractitionerHistory, PractitionerOtherNameHistory
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName
from tests.factories import make_user
from tests.route_helpers import (
    fetch_event_types_about_records_on_app_event_loop,
    make_pa_with_sign_in_email_on_app_event_loop,
    run_on_app_event_loop,
)

_PROFILE_ENDPOINT = '/api/me/profile'
_KANSAS_RESIDENCE = {
    'line1': '100 Sample Street',
    'city': 'Sample City',
    'region': 'KS',
    'postal_code': '66601',
    'country_code': 'US',
}
_VERIFIED_AT = datetime(2026, 10, 20, tzinfo=timezone.utc)
_EMPTY_PROFILE_FIELDS = {
    'legal_first_name': None,
    'legal_middle_name': None,
    'legal_last_name': None,
    'name_suffix': None,
    'date_of_birth': None,
    'residence': None,
    'phone': None,
    'npi': None,
    'pa_program_name': None,
    'pa_program_graduation_year': None,
    'nccpa_certification_number': None,
    'nccpa_certification_status': None,
    'nccpa_certification_expires_on': None,
    'other_names': [],
    'verified': {},
}
# The profile fields of the PA that make_practitioner inserts when given no other values.
_PAT_ASSISTANT_PROFILE_FIELDS = {
    **_EMPTY_PROFILE_FIELDS,
    'legal_first_name': 'Pat',
    'legal_last_name': 'Assistant',
    'date_of_birth': '1990-01-01',
}
_SMITH_OTHER_NAME = {
    'first_name': None,
    'middle_name': None,
    'last_name': 'Smith',
    'name_suffix': None,
}


def _profile_response_body(email: str, **fields: object) -> dict:
    """Return the profile response for Pat Assistant with the sign-in ``email``; ``fields`` replace the values of ``_PAT_ASSISTANT_PROFILE_FIELDS``."""
    return {'data': {**_PAT_ASSISTANT_PROFILE_FIELDS, 'email': email, **fields}}


@pytest.fixture
def pa(client: TestClient, route_db_session: AsyncSession) -> tuple[str, Practitioner]:
    """Insert Pat Assistant, a PA no state has verified anything about. Return their sign-in email and practitioner record."""
    return make_pa_with_sign_in_email_on_app_event_loop(client, route_db_session)


@pytest.fixture
def verified_pa(client: TestClient, route_db_session: AsyncSession) -> tuple[str, Practitioner]:
    """Insert a PA whose date of birth, other name (Smith), and NCCPA number Kansas verified at ``_VERIFIED_AT``. Return their sign-in email and practitioner record."""
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        date_of_birth=date(1988, 3, 14),
        nccpa_certification_number='1234567',
        identity_verified_by_state='KS',
        identity_verified_at=_VERIFIED_AT,
        certification_verified_by_state='KS',
        certification_verified_at=_VERIFIED_AT,
    )

    async def _insert_other_name() -> None:
        assert practitioner.id is not None
        route_db_session.add(
            PractitionerOtherName(
                practitioner_id=practitioner.id,
                last_name='Smith',
                created_by=practitioner.created_by,
            )
        )
        await route_db_session.flush()

    run_on_app_event_loop(client, _insert_other_name)
    return email, practitioner


def _fetch_practitioner(
    client: TestClient, session: AsyncSession, practitioner_id: int | None
) -> Practitioner:
    """Read the practitioner's row again from the database, discarding what the session had loaded."""

    async def _fetch_practitioner_ignoring_loaded_objects() -> Practitioner:
        session.expunge_all()
        practitioner = await session.get(Practitioner, practitioner_id)
        assert practitioner is not None
        return practitioner

    return run_on_app_event_loop(client, _fetch_practitioner_ignoring_loaded_objects)


def test_reading_a_profile_with_only_a_name_and_date_of_birth_returns_the_other_fields_empty(
    client, pa_auth_header, route_db_session
):
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        legal_first_name='Jordan',
        legal_last_name='Sample',
        date_of_birth=date(1990, 1, 1),
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    assert response.json()['data'] == {
        **_EMPTY_PROFILE_FIELDS,
        'legal_first_name': 'Jordan',
        'legal_last_name': 'Sample',
        'date_of_birth': '1990-01-01',
        'email': email,
    }


def test_reading_a_profile_with_a_correspondence_email_returns_it_instead_of_the_sign_in_email(
    client, pa_auth_header, route_db_session
):
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client, route_db_session, correspondence_email='jordan.sample@example.com'
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body('jordan.sample@example.com'),
    )


def test_saving_the_profile_returns_and_stores_the_fields_sent(
    client, pa_auth_header, route_db_session
):
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client, route_db_session, legal_first_name='Jordan', legal_last_name='Sample'
    )

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'residence': _KANSAS_RESIDENCE,
            'nccpa_certification_number': '1234567',
            'other_names': [{'first_name': 'Jordan', 'last_name': 'Smith'}],
        },
        headers=pa_auth_header(email),
    )

    saved = {
        **_EMPTY_PROFILE_FIELDS,
        'legal_first_name': 'Jordan',
        'legal_last_name': 'Sample',
        'date_of_birth': '1988-03-14',
        'residence': {**_KANSAS_RESIDENCE, 'line2': None},
        'email': email,
        'nccpa_certification_number': '1234567',
        'other_names': [
            {'first_name': 'Jordan', 'middle_name': None, 'last_name': 'Smith', 'name_suffix': None}
        ],
    }
    assert (response.status_code, response.json()) == (200, {'data': saved})
    assert client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email)).json() == {'data': saved}
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert stored.date_of_birth == date(1988, 3, 14)


def test_saving_an_nccpa_number_removes_the_spaces_around_it(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': ' 1234567 '},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(email, nccpa_certification_number='1234567'),
    )


def test_saving_the_rest_of_the_uniform_data_set_returns_and_stores_it(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    fields = {
        'legal_first_name': 'Jordan',
        'legal_middle_name': 'Lee',
        'legal_last_name': 'Sample',
        'name_suffix': 'Jr.',
        'phone': '7855550100',
        'npi': '1234567893',
        'pa_program_name': 'Sample University PA Program',
        'pa_program_graduation_year': 2014,
        'nccpa_certification_status': 'Certified',
        'nccpa_certification_expires_on': '2027-12-31',
    }

    response = client.patch(_PROFILE_ENDPOINT, json=fields, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        200,
        # The save leaves alone the date of birth, which it does not send.
        _profile_response_body(email, **fields),
    )
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (stored.name_suffix, stored.pa_program_graduation_year) == ('Jr.', 2014)


def test_saving_every_group_of_fields_records_the_pa_as_who_entered_each(
    client, pa_auth_header, route_db_session, pa
):
    """The practitioner record keeps its fields in five groups. Each has a column for the user who entered it."""
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'residence': _KANSAS_RESIDENCE,
            'phone': '7855550100',
            'pa_program_name': 'Sample University PA Program',
            'nccpa_certification_number': '1234567',
        },
        headers=pa_auth_header(email),
    )

    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (
        stored.identity_entered_by,
        stored.residence_entered_by,
        stored.contact_entered_by,
        stored.education_entered_by,
        stored.certification_entered_by,
    ) == (practitioner.user_id,) * 5


def test_saving_only_an_npi_records_the_pa_as_who_entered_no_group(
    client, pa_auth_header, route_db_session, pa
):
    """The NPI is not in the uniform data set, so it belongs to no group."""
    email, practitioner = pa

    client.patch(_PROFILE_ENDPOINT, json={'npi': '1234567893'}, headers=pa_auth_header(email))

    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (stored.npi, stored.identity_entered_by, stored.contact_entered_by) == (
        '1234567893',
        None,
        None,
    )


@pytest.mark.parametrize(
    'written', ['(785) 555-0100', '785.555.0100', '+1 785 555 0100', '1-785-555-0100']
)
def test_saving_a_phone_number_with_punctuation_or_a_leading_1_stores_its_10_digits(
    client, pa_auth_header, pa, written
):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT, json={'phone': written}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(email, phone='7855550100'),
    )


@pytest.mark.parametrize(
    'written',
    ['555-0100', '27855550100', 'call 7855550100', '７８５５５５０１００'],
    ids=['7_digits', '11_digits_not_starting_with_1', 'letters', 'full_width_digits'],
)
def test_saving_a_phone_number_that_is_not_10_us_digits_returns_422(
    client, pa_auth_header, pa, written
):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT, json={'phone': written}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.phone: Value error, Enter a US phone number with 10 digits'],
        },
    )


@pytest.mark.parametrize(
    ('field', 'value', 'detail'),
    [
        ('npi', '123456789', "body.npi: String should match pattern '^\\d{10}$'"),
        (
            'pa_program_graduation_year',
            1949,
            'body.pa_program_graduation_year: Input should be greater than or equal to 1950',
        ),
        (
            'pa_program_graduation_year',
            2101,
            'body.pa_program_graduation_year: Input should be less than or equal to 2100',
        ),
        (
            'nccpa_certification_status',
            'Lapsed',
            "body.nccpa_certification_status: Input should be 'Certified', 'Not Certified' or "
            "'Not Certified - Revoked'",
        ),
    ],
    ids=[
        'npi_of_9_digits',
        'graduation_year_before_1950',
        'graduation_year_after_2100',
        'nccpa_status_that_is_not_one_of_the_three',
    ],
)
def test_saving_a_value_outside_what_its_field_allows_returns_422(
    client, pa_auth_header, pa, field, value, detail
):
    email, _ = pa

    response = client.patch(_PROFILE_ENDPOINT, json={field: value}, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [detail]},
    )


def test_saving_only_the_nccpa_number_records_the_pa_as_who_entered_only_the_certification_group(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': '1234567'},
        headers=pa_auth_header(email),
    )

    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (
        stored.certification_entered_by,
        stored.residence_entered_by,
        stored.identity_entered_by,
    ) == (practitioner.user_id, None, None)


def test_changing_an_address_a_state_verified_succeeds_and_keeps_the_verification(
    client, pa_auth_header, route_db_session
):
    """The address stays the PA's to change after a state verifies it, because the PA reports address changes (Rule 4 §4.3(e))."""
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        residence_verified_by_state='KS',
        residence_verified_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )

    response = client.patch(
        _PROFILE_ENDPOINT, json={'residence': _KANSAS_RESIDENCE}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email,
            residence={**_KANSAS_RESIDENCE, 'line2': None},
            verified={
                'residence': {
                    'state_code': 'KS',
                    'verified_at': '2026-06-01T00:00:00Z',
                    'pa_can_change': True,
                }
            },
        ),
    )
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert stored.residence_verified_by_state == 'KS'


def test_saving_a_change_emits_one_profile_changed_event(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': _KANSAS_RESIDENCE, 'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_saving_the_same_values_a_second_time_emits_no_second_event(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    body = {'residence': _KANSAS_RESIDENCE, 'other_names': [{'last_name': 'Smith'}]}
    client.patch(_PROFILE_ENDPOINT, json=body, headers=pa_auth_header(email))

    client.patch(_PROFILE_ENDPOINT, json=body, headers=pa_auth_header(email))

    # One event, from the first save.
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_saving_other_names_replaces_the_whole_list(client, pa_auth_header, pa):
    email, _ = pa
    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(email, other_names=[{**_SMITH_OTHER_NAME, 'last_name': 'Jones'}]),
    )


def test_an_other_name_no_longer_listed_is_marked_removed_and_its_history_kept(
    client, pa_auth_header, route_db_session, pa
):
    email, practitioner = pa
    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    async def _fetch_other_names_and_their_history() -> tuple[
        list[PractitionerOtherName], list[PractitionerOtherNameHistory]
    ]:
        names = (
            await route_db_session.scalars(
                select(PractitionerOtherName).where(
                    col(PractitionerOtherName.practitioner_id) == practitioner.id
                )
            )
        ).all()
        history_rows = (
            await route_db_session.scalars(
                select(PractitionerOtherNameHistory).where(
                    col(PractitionerOtherNameHistory.entity_id).in_([n.id for n in names])
                )
            )
        ).all()
        return list(names), list(history_rows)

    names, history_rows = run_on_app_event_loop(client, _fetch_other_names_and_their_history)
    assert {(name.last_name, name.removed_at is not None) for name in names} == {
        ('Smith', True),
        ('Jones', False),
    }
    # One row each for adding Smith, removing Smith, and adding Jones.
    assert len(history_rows) == 3


def test_changing_only_other_names_writes_practitioner_history_and_a_profile_changed_event(
    client, pa_auth_header, route_db_session, pa
):
    """Other names are rows of their own table, so a change to them must still be recorded against the practitioner."""
    email, practitioner = pa

    client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'last_name': 'Smith'}]},
        headers=pa_auth_header(email),
    )

    async def _fetch_practitioner_history() -> list[PractitionerHistory]:
        statement = select(PractitionerHistory).where(
            col(PractitionerHistory.entity_id) == practitioner.id
        )
        return list((await route_db_session.scalars(statement)).all())

    [history_row] = run_on_app_event_loop(client, _fetch_practitioner_history)
    # The only column of the practitioner's own row that changed is who entered their identity.
    assert set(history_row.updated or {}) == {'identity_entered_by'}
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


def test_reading_a_profile_whose_address_has_only_its_first_line_returns_the_rest_empty(
    client, pa_auth_header, route_db_session
):
    """Staff or an import may have entered part of an address, which the route must show and not reject."""
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client, route_db_session, residence_line1='1 Main Street'
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email,
            residence={
                'line1': '1 Main Street',
                'line2': None,
                'city': None,
                'region': None,
                'postal_code': None,
                'country_code': None,
            },
        ),
    )


@pytest.mark.parametrize('country_code', ['usa', 'CA'], ids=['us_written_as_usa', 'canada'])
def test_saving_a_residence_whose_country_code_is_not_us_returns_422(
    client, pa_auth_header, pa, country_code
):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': {**_KANSAS_RESIDENCE, 'country_code': country_code}},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ["body.residence.country_code: String should match pattern '^US$'"],
        },
    )


def test_saving_a_residence_with_a_blank_city_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'residence': {**_KANSAS_RESIDENCE, 'city': '  '}},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {
            'code': 'VALIDATION_ERROR',
            'details': ['body.residence.city: String should have at least 1 character'],
        },
    )


def test_saving_an_other_name_without_a_last_name_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'other_names': [{'first_name': 'Jordan'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['body.other_names.0.last_name: Field required']},
    )


@pytest.mark.parametrize(
    ('field', 'message'),
    [
        ('legal_first_name', 'A legal first name cannot be removed'),
        ('legal_last_name', 'A legal last name cannot be removed'),
    ],
    ids=['legal_first_name', 'legal_last_name'],
)
def test_removing_the_legal_first_or_last_name_returns_422(
    client, pa_auth_header, pa, field, message
):
    email, _ = pa

    response = client.patch(_PROFILE_ENDPOINT, json={field: None}, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': [f'body.{field}: Value error, {message}']},
    )


def test_saving_a_field_the_profile_does_not_have_returns_422(client, pa_auth_header, pa):
    email, _ = pa

    response = client.patch(
        _PROFILE_ENDPOINT, json={'sex_code': 'F'}, headers=pa_auth_header(email)
    )

    assert (response.status_code, response.json()) == (
        422,
        {'code': 'VALIDATION_ERROR', 'details': ['body.sex_code: Extra inputs are not permitted']},
    )


def test_reading_the_profile_without_a_practitioner_record_returns_404(
    client, pa_auth_header, route_db_session
):
    user_without_practitioner = run_on_app_event_loop(
        client, lambda: make_user(route_db_session, role='licensee')
    )

    response = client.get(
        _PROFILE_ENDPOINT, headers=pa_auth_header(user_without_practitioner.email)
    )

    assert (response.status_code, response.json()) == (
        404,
        {'code': 'NOT_FOUND', 'details': ['You have no practitioner record']},
    )


def test_the_profile_lists_each_field_a_state_verified_with_the_state_and_time(
    client, pa_auth_header, verified_pa
):
    email, _ = verified_pa

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    verified_by_kansas = {
        'state_code': 'KS',
        'verified_at': '2026-10-20T00:00:00Z',
        'pa_can_change': False,
    }
    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email,
            date_of_birth='1988-03-14',
            nccpa_certification_number='1234567',
            other_names=[_SMITH_OTHER_NAME],
            verified={
                'legal_first_name': verified_by_kansas,
                'legal_middle_name': verified_by_kansas,
                'legal_last_name': verified_by_kansas,
                'name_suffix': verified_by_kansas,
                'date_of_birth': verified_by_kansas,
                'other_names': verified_by_kansas,
                'nccpa_certification_number': verified_by_kansas,
                'nccpa_certification_status': verified_by_kansas,
                'nccpa_certification_expires_on': verified_by_kansas,
            },
        ),
    )


def test_the_profile_lists_a_verified_address_phone_and_email_as_ones_the_pa_can_change(
    client, pa_auth_header, route_db_session
):
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        residence_verified_by_state='KS',
        residence_verified_at=_VERIFIED_AT,
        contact_verified_by_state='KS',
        contact_verified_at=_VERIFIED_AT,
    )

    response = client.get(_PROFILE_ENDPOINT, headers=pa_auth_header(email))

    changeable = {
        'state_code': 'KS',
        'verified_at': '2026-10-20T00:00:00Z',
        'pa_can_change': True,
    }
    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email, verified={'residence': changeable, 'phone': changeable, 'email': changeable}
        ),
    )


def test_changing_a_phone_number_a_state_verified_succeeds_and_keeps_the_verification(
    client, pa_auth_header, route_db_session
):
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        phone='7855550100',
        contact_verified_by_state='KS',
        contact_verified_at=_VERIFIED_AT,
    )

    response = client.patch(
        _PROFILE_ENDPOINT, json={'phone': '7855550199'}, headers=pa_auth_header(email)
    )

    verified_and_changeable = {
        'state_code': 'KS',
        'verified_at': '2026-10-20T00:00:00Z',
        'pa_can_change': True,
    }
    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email,
            phone='7855550199',
            verified={'phone': verified_and_changeable, 'email': verified_and_changeable},
        ),
    )
    stored = _fetch_practitioner(client, route_db_session, practitioner.id)
    assert (stored.contact_verified_by_state, stored.contact_verified_at) == ('KS', _VERIFIED_AT)
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]


@pytest.mark.parametrize(
    ('group', 'stored_values', 'change'),
    [
        ('identity', {'legal_last_name': 'Sample'}, {'legal_last_name': 'Changed'}),
        ('education', {'pa_program_graduation_year': 2014}, {'pa_program_graduation_year': 2015}),
        (
            'certification',
            {'nccpa_certification_status': 'Certified'},
            {'nccpa_certification_status': 'Not Certified'},
        ),
    ],
    ids=['legal_last_name', 'pa_program_graduation_year', 'nccpa_certification_status'],
)
def test_changing_a_name_education_or_certification_field_a_state_verified_returns_409(
    client, pa_auth_header, route_db_session, group, stored_values, change
):
    email, practitioner = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        **stored_values,
        **{f'{group}_verified_by_state': 'KS', f'{group}_verified_at': _VERIFIED_AT},
    )

    response = client.patch(_PROFILE_ENDPOINT, json=change, headers=pa_auth_header(email))

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'VERIFIED_BY_STATE', 'details': list(change)},
    )
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, practitioner)
        == []
    )


def test_changing_an_nccpa_number_a_state_verified_returns_409_and_emits_no_event(
    client, pa_auth_header, route_db_session, verified_pa
):
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'nccpa_certification_number': '7654321'},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'VERIFIED_BY_STATE', 'details': ['nccpa_certification_number']},
    )
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, practitioner)
        == []
    )


def test_changing_a_date_of_birth_and_other_names_a_state_verified_returns_409_and_emits_no_event(
    client, pa_auth_header, route_db_session, verified_pa
):
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={'date_of_birth': '1988-03-15', 'other_names': [{'last_name': 'Jones'}]},
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()) == (
        409,
        {'code': 'VERIFIED_BY_STATE', 'details': ['date_of_birth', 'other_names']},
    )
    assert (
        fetch_event_types_about_records_on_app_event_loop(client, route_db_session, practitioner)
        == []
    )


def test_filling_in_an_empty_date_of_birth_in_an_identity_a_state_verified_succeeds(
    client, pa_auth_header, route_db_session
):
    """A state's import can mark a PA's identity verified before it knows their date of birth, so the PA may fill it in once."""
    email, _ = make_pa_with_sign_in_email_on_app_event_loop(
        client,
        route_db_session,
        date_of_birth=None,
        identity_verified_by_state='KS',
        identity_verified_at=_VERIFIED_AT,
    )

    response = client.patch(
        _PROFILE_ENDPOINT, json={'date_of_birth': '1988-03-14'}, headers=pa_auth_header(email)
    )

    verified_by_kansas = {
        'state_code': 'KS',
        'verified_at': '2026-10-20T00:00:00Z',
        'pa_can_change': False,
    }
    assert (response.status_code, response.json()) == (
        200,
        _profile_response_body(
            email,
            date_of_birth='1988-03-14',
            verified={
                'legal_first_name': verified_by_kansas,
                'legal_middle_name': verified_by_kansas,
                'legal_last_name': verified_by_kansas,
                'name_suffix': verified_by_kansas,
                'date_of_birth': verified_by_kansas,
                'other_names': verified_by_kansas,
            },
        ),
    )


def test_saving_verified_fields_with_the_values_they_already_have_succeeds(
    client, pa_auth_header, route_db_session, verified_pa
):
    """The form sends every field on each save, so a verified field sent unchanged must not be refused."""
    email, practitioner = verified_pa

    response = client.patch(
        _PROFILE_ENDPOINT,
        json={
            'date_of_birth': '1988-03-14',
            'nccpa_certification_number': '1234567',
            'other_names': [{'last_name': 'Smith'}],
            'residence': _KANSAS_RESIDENCE,
        },
        headers=pa_auth_header(email),
    )

    assert (response.status_code, response.json()['data']['residence']) == (
        200,
        {**_KANSAS_RESIDENCE, 'line2': None},
    )
    # The event is for the address, the one field that changed.
    assert fetch_event_types_about_records_on_app_event_loop(
        client, route_db_session, practitioner
    ) == [EventType.PRACTITIONER_PROFILE_CHANGED]
